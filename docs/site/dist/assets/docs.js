(() => {
  const $ = (selector) => document.querySelector(selector);
  const toast = (message) => {
    $('#toast').textContent = message;
    $('#toast').classList.add('visible');
    clearTimeout(window.toastTimer);
    window.toastTimer = setTimeout(() => $('#toast').classList.remove('visible'), 2000);
  };
  async function copy(text) {
    try {
      if (navigator.clipboard && window.isSecureContext) await navigator.clipboard.writeText(text);
      else throw new Error('fallback');
    } catch (_) {
      const field = document.createElement('textarea');
      field.value = text; field.style.position = 'fixed'; field.style.opacity = '0';
      document.body.append(field); field.select();
      const success = document.execCommand('copy'); field.remove();
      if (!success) { toast('请选择文本后复制'); return; }
    }
    toast('已复制');
  }
  document.querySelectorAll('.copy-code').forEach(button => {
    button.addEventListener('click', () => copy(button.closest('.code-block').querySelector('code').textContent));
  });
  $('#copy-page').addEventListener('click', () => copy(JSON.parse($('#page-markdown').textContent)));
  function updateThemeButton() {
    const dark = document.documentElement.dataset.theme === 'dark';
    $('#theme-toggle').setAttribute('aria-label', dark ? '切换浅色模式' : '切换深色模式');
    $('#theme-toggle').title = dark ? '切换浅色模式' : '切换深色模式';
  }
  $('#theme-toggle').addEventListener('click', () => {
    const theme = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem('touchtrace-docs-theme', theme); } catch (_) {}
    updateThemeButton();
  });
  updateThemeButton();
  function menu(open) {
    document.body.classList.toggle('menu-open', open);
    $('#menu-toggle').setAttribute('aria-expanded', String(open));
    $('#menu-toggle').setAttribute('aria-label', open ? '关闭章节导航' : '打开章节导航');
  }
  $('#menu-toggle').addEventListener('click', () => menu(!document.body.classList.contains('menu-open')));
  $('#nav-shade').addEventListener('click', () => menu(false));
  const dialog = $('#search-dialog');
  const input = $('#search-input');
  function results(query) {
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    let entries = (window.DOCS_INDEX || []).map(entry => {
      const title = entry.title.toLowerCase(), text = entry.text.toLowerCase();
      const score = words.reduce((sum, word) => sum + (title.includes(word) ? 10 : text.includes(word) ? 1 : -100), 0);
      return {...entry, score};
    }).filter(entry => entry.score >= 0).sort((a,b) => b.score-a.score).slice(0, words.length ? 12 : 6);
    const root = $('#search-results'); root.replaceChildren();
    if (!entries.length) {
      const empty = document.createElement('p'); empty.className='search-empty';
      empty.textContent='没有找到相关内容，试试“校准”“清单”或“技能”。'; root.append(empty); return;
    }
    for (const entry of entries) {
      const link = document.createElement('a'); link.className='search-result'; link.href=entry.url;
      const group=document.createElement('small'); group.textContent=entry.group;
      const title=document.createElement('strong'); title.textContent=entry.title;
      const snippet=document.createElement('p');
      const text=entry.text.replace(/\s+/g,' ');
      const at=words.length ? Math.max(0,text.toLowerCase().indexOf(words[0])-22) : 0;
      snippet.textContent=(at ? '…' : '')+text.slice(at,at+105)+(text.length>at+105 ? '…' : '');
      link.append(group,title,snippet); root.append(link);
    }
  }
  function openSearch() { menu(false); results(input.value); dialog.showModal(); input.focus(); }
  $('#open-search').addEventListener('click',openSearch);
  input.addEventListener('input',()=>results(input.value));
  input.addEventListener('keydown',event=>{
    if (event.key==='ArrowDown') { event.preventDefault(); $('#search-results a')?.focus(); }
    if (event.key==='Enter') { event.preventDefault(); $('#search-results a')?.click(); }
  });
  dialog.addEventListener('click',event=>{
    if(event.target===dialog){const rect=dialog.getBoundingClientRect();if(event.clientX<rect.left||event.clientX>rect.right||event.clientY<rect.top||event.clientY>rect.bottom)dialog.close();}
  });
  document.addEventListener('keydown',event=>{
    if((event.ctrlKey||event.metaKey)&&event.key.toLowerCase()==='k'){event.preventDefault();if(dialog.open)dialog.close();else openSearch();}
    if(event.key==='Escape')menu(false);
  });
  const headings=[...document.querySelectorAll('.prose h2[id], .prose h3[id]')];
  let ticking=false;
  function updateToc(){
    let active='main';for(const heading of headings){if(heading.getBoundingClientRect().top<=130)active=heading.id;}
    document.querySelectorAll('.toc a').forEach(link=>link.classList.toggle('active',link.hash==='#'+active));ticking=false;
  }
  window.addEventListener('scroll',()=>{if(!ticking){requestAnimationFrame(updateToc);ticking=true;}},{passive:true});
  updateToc();
})();
