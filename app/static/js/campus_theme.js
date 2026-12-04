(() => {
  const button=document.getElementById('campus-menu'), side=document.getElementById('campus-sidebar'), backdrop=document.getElementById('campus-backdrop');
  if(!button||!side||!backdrop)return;
  const setOpen=(open,restore=false)=>{side.classList.toggle('is-open',open);backdrop.hidden=!open;button.setAttribute('aria-expanded',String(open));button.setAttribute('aria-label',open?'Close navigation':'Open navigation');if(restore)button.focus();};
  button.addEventListener('click',()=>setOpen(!side.classList.contains('is-open')));
  backdrop.addEventListener('click',()=>setOpen(false,true));
  document.addEventListener('keydown',event=>{if(event.key==='Escape'&&side.classList.contains('is-open'))setOpen(false,true);});
  matchMedia('(min-width: 901px)').addEventListener('change',event=>{if(event.matches)setOpen(false);});
})();
