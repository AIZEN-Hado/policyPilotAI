'use strict';
document.getElementById('login-form').onsubmit=async event=>{
 event.preventDefault();
 const signup=event.submitter?.id==='sign-up',buttons=document.querySelectorAll('#login-form button'),error=document.getElementById('login-error');
 buttons.forEach(b=>b.disabled=true);error.hidden=true;
 try{
  const response=await fetch(signup?'/api/auth/signup':'/api/auth/login',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json'},body:JSON.stringify({username:document.getElementById('username').value,password:document.getElementById('password').value,invite:document.getElementById('invite').value})});
  document.getElementById('password').value='';
  if(!response.ok){let data;try{data=await response.json();}catch{throw Error('Sign in unavailable. Try again later.');}throw Error(data.detail||'Sign in unavailable.');}
  location.replace('/');
 }catch(e){error.textContent=e.message;error.hidden=false;}
 finally{buttons.forEach(b=>b.disabled=false);}
};
