"""Score the production PDF reviewer against manually labeled synthetic PDFs."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid
import zlib

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from pilot.pdf_review import ocr_available, pdf_review_available, review_documents
from pilot.storage import LocalStorage

KINDS = {'01_schedule.pdf': 'schedule', '02_wording.pdf': 'policy',
         '03_endorsement.pdf': 'endorsement', '04_claim_form.pdf': 'claim_form',
         '05_discharge.pdf': 'discharge', '06_bill.pdf': 'bill'}


def scan_copy(source, target):
    """Reproduce a grayscale, low-resolution scan with no embedded text."""
    pgm = subprocess.check_output(
        ['pdftoppm', '-f', '1', '-l', '1', '-scale-to', '900', '-singlefile', '-gray', str(source)],
        timeout=15,
    )
    magic, size, depth, pixels = pgm.split(b'\n', 3)
    width, height = map(int, size.split())
    if magic != b'P5' or depth != b'255' or len(pixels) != width * height:
        raise ValueError('Unexpected grayscale raster format')
    compressed = zlib.compress(pixels)
    image = (f'<< /Type /XObject /Subtype /Image /Width {width} /Height {height}'
             f' /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode /Length {len(compressed)} >>'
             '\nstream\n').encode() + compressed + b'\nendstream'
    commands = f'q {width} 0 0 {height} 0 0 cm /Raster Do Q'.encode()
    objects = [
        b'<< /Type /Catalog /Pages 2 0 R >>',
        b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
        (f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width} {height}] /Contents 4 0 R'
         ' /Resources << /XObject << /Raster 5 0 R >> >> >>').encode(),
        f'<< /Length {len(commands)} >>\nstream\n'.encode() + commands + b'\nendstream',
        image,
    ]
    pdf = bytearray(b'%PDF-1.4\n')
    offsets = [0]
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf += f'{index} 0 obj\n'.encode() + obj + b'\nendobj\n'
    start = len(pdf)
    pdf += f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode()
    pdf += b''.join(f'{offset:010d} 00000 n \n'.encode() for offset in offsets[1:])
    pdf += f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n'.encode()
    target.write_bytes(pdf)


def evaluate(case, expected, scan=False):
    with tempfile.TemporaryDirectory() as directory:
        storage = LocalStorage(Path(directory) / 'originals')
        documents = []
        for filename, kind in KINDS.items():
            source = ROOT / 'data/synthetic/exemplars' / case / filename
            if not source.is_file():
                continue
            if scan and kind == 'schedule':
                scan_path = Path(directory) / filename
                scan_copy(source, scan_path)
                source = scan_path
            content = source.read_bytes()
            doc_id = str(uuid.uuid4())
            storage.put(doc_id, source)
            documents.append({'id': doc_id, 'filename': filename, 'kind': kind,
                              'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()})
        result = review_documents(documents, storage, max_file=10 * 1024 * 1024, max_pages=20)
    pages = {(doc['id'], page['page']): page['text'] for doc in documents for page in doc['pages']}
    fields, counts = {}, Counter()
    for name, (status, value, sources) in expected.items():
        actual = result['review_fields']['fields'][name]
        supported = set()
        for citation in actual['candidates']:
            text = pages.get((citation['document_id'], citation['page']), '')
            start, end = citation['start_offset'], citation['end_offset']
            counts['emitted_citations'] += 1
            if 0 <= start < end <= len(text) and text[start:end] == citation['source_text']:
                counts['valid_offsets'] += 1
                supported.add((citation['filename'], citation['page'], citation['value']))
        counts['fields'] += 1
        counts['matching_statuses'] += actual['status'] == status
        counts['required_sources'] += len(sources)
        counts['matched_required_sources'] += sum(tuple(source) in supported for source in sources)
        if actual['value'] is not None:
            counts['resolved_correctly' if actual['value'] == value else 'wrong_resolutions'] += 1
        else:
            counts['expected_abstentions' if value is None else 'missed_resolutions'] += 1
        fields[name] = {'expected_status': status, 'status': actual['status'],
                        'expected_value': value, 'value': actual['value'],
                        'missing_sources': [source for source in sources if tuple(source) not in supported]}
    return {'counts': dict(sorted(counts.items())), 'fields': fields, 'ocr_pages': result['ocr_pages']}


def main():
    if not pdf_review_available() or not ocr_available():
        raise SystemExit('Install Poppler, Tesseract and prlimit to run the PDF benchmark.')
    labels = json.loads(Path(__file__).with_name('labels.json').read_text())
    reports = {case: evaluate(case, expected) for case, expected in labels.items()}
    scan_labels = dict(labels['SYN-C003'])
    for field in ('POLICY_ID', 'MEMBER_ID', 'ROOM_LIMIT', 'SUM_INSURED'):
        scan_labels[field] = ['needs_verification', None, scan_labels[field][2]]
    reports['SYN-C003-low-resolution-schedule'] = evaluate('SYN-C003', scan_labels, scan=True)
    print(json.dumps(reports, indent=2))


if __name__ == '__main__':
    main()
