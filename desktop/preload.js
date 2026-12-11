const { contextBridge, ipcRenderer } = require('electron')

contextBridge.exposeInMainWorld('eidolonWin', {
  minimize: () => ipcRenderer.send('win:min'),
  toggleMax: () => ipcRenderer.send('win:max'),
  close: () => ipcRenderer.send('win:close'),
  // 打开谁的对话，就把图标换成谁
  setCharacter: (characterId) => ipcRenderer.send('eidolon:character', characterId),
})

/**
 * 这里在页面脚本之前就把"新界面"搭好：
 * - 顶部让出 30px、100dvh 相应缩短
 * - 顶栏和三个按钮直接画出来（不再等页面加载完）
 * - 旧的散装礼物注记先隐藏，交给合并脚本换成一条小胶囊
 * - 礼物汇总条与注记统一缩小字号、压缩间距
 * 这样任何刷新、切换对话框都不会闪回到旧界面。
 */
;(function shell() {
  try {
    if (location.host !== '127.0.0.1:3000') return
  } catch (e) {
    return
  }

  const CSS =
    'html{padding-top:30px !important;box-sizing:border-box !important;height:100% !important;}' +
    '.h-dvh{height:calc(100dvh - 30px) !important;}' +
    '.min-h-dvh{min-height:calc(100dvh - 30px) !important;}' +
    // 网页把所有层的底色都设成了透明（为了露出主题图），没设主题图时透出的是窗口的深色底，
    // 页面上就成了大片黑块。这里补上底色：顶部 30px 窗口条保持深色，下面用页面本来的底色。
    'html{background-image:linear-gradient(to bottom,#0e0e12 0,#0e0e12 30px,var(--background) 30px) !important;' +
    'background-repeat:no-repeat !important;background-attachment:fixed !important;}' +
    // 同一条"全部透明"规则还误伤了小元素：它想放过聊天气泡（data-slot=message-bubble），
    // 但这一版网页的气泡叫 bubble-content；分隔线、统计图的柱子和底槽也被抹掉了。逐个补回来。
    // 选择器里重复类名是为了权重压过那条规则（它的权重是 0,3,2）。
    'html body div[data-slot=bubble][class*="bg-bubble-her"]>div[data-slot=bubble-content]{background-color:var(--bubble-her) !important;}' +
    'html body div[data-slot=bubble][class*="bg-producer-ink"]>div[data-slot=bubble-content]{background-color:var(--producer-ink) !important;}' +
    'html body div.bg-border.bg-border.bg-border{background-color:var(--border) !important;}' +
    'html body div.bg-muted.bg-muted.bg-muted{background-color:var(--muted) !important;}' +
    'html body div.bg-her-bar.bg-her-bar.bg-her-bar{background-color:var(--her-bar) !important;}' +

    '#__eid_bar{position:fixed;top:0;left:0;right:0;height:30px;z-index:2147483647;' +
    'display:flex;align-items:center;justify-content:flex-end;background:transparent;pointer-events:none;}' +
    '#__eid_bar .grip{position:absolute;left:0;right:0;top:0;height:30px;-webkit-app-region:drag;}' +
    '#__eid_bar .btns{display:flex;gap:2px;padding-right:6px;pointer-events:auto;-webkit-app-region:no-drag;}' +
    '#__eid_bar button{position:relative;width:36px;height:24px;padding:0;margin:0;background:transparent;' +
    'border:0;border-radius:5px;cursor:pointer;transition:background .15s;}' +
    '#__eid_bar button:hover{background:rgba(255,255,255,.16);}' +
    '#__eid_bar button:active{background:rgba(255,255,255,.28);}' +
    '#__eid_bar button.cl:hover{background:rgba(232,17,35,.85);}' +
    '#__eid_bar .i{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);}' +
    '#__eid_bar .i.min{width:11px;height:1px;background:rgba(255,255,255,.9);}' +
    '#__eid_bar .i.max{width:9px;height:9px;border:1px solid rgba(255,255,255,.9);}' +
    '#__eid_bar .i.close{width:11px;height:11px;}' +
    '#__eid_bar .i.close:before,#__eid_bar .i.close:after{content:"";position:absolute;left:0;top:5px;' +
    'width:11px;height:1px;background:rgba(255,255,255,.9);}' +
    '#__eid_bar .i.close:before{transform:rotate(45deg);}' +
    '#__eid_bar .i.close:after{transform:rotate(-45deg);}' +
    '#__eid_gift_summary{display:flex;align-items:center;justify-content:center;gap:5px;' +
    'margin:2px auto;padding:1px 9px;max-width:78%;width:fit-content;border-radius:999px;' +
    'background:rgba(255,255,255,.05);color:rgba(255,255,255,.6);' +
    'font:10.5px/1.5 "Microsoft YaHei UI",sans-serif;}' +
    '#__eid_gift_summary .ic{display:flex;align-items:center;color:#ffbad6;flex:0 0 auto;}' +
    '#__eid_gift_summary .tx{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}' +
    '#__eid_gift_summary.bump{animation:__eidBump .38s ease-out;}' +
    '@keyframes __eidBump{0%{transform:scale(.94);}45%{transform:scale(1.04);}100%{transform:scale(1);}}' +
    '#__eid_curtain{position:fixed;inset:0;z-index:2147483647;background:#0b0b0f;display:flex;' +
    'align-items:center;justify-content:center;transition:opacity .25s;}' +
    '#__eid_curtain .ring{width:22px;height:22px;border-radius:50%;border:2px solid rgba(255,255,255,.12);' +
    'border-top-color:#ffbad6;animation:__eidSpin .8s linear infinite;}' +
    '@keyframes __eidSpin{to{transform:rotate(360deg);}}'

  function ensureStyle(doc) {
    if (doc.getElementById('__eid_early')) return
    const style = doc.createElement('style')
    style.id = '__eid_early'
    style.textContent = CSS
    ;(doc.head || doc.documentElement).appendChild(style)
  }

  function icon(name) {
    const span = document.createElement('span')
    span.className = 'i ' + name
    return span
  }

  function button(title, iconName, onClick, extra) {
    const b = document.createElement('button')
    if (extra) b.className = extra
    b.title = title
    b.appendChild(icon(iconName))
    b.addEventListener('click', (e) => {
      e.preventDefault()
      e.stopPropagation()
      try { onClick() } catch (err) { /* ignore */ }
    })
    return b
  }

  function ensureBar(doc) {
    if (doc.getElementById('__eid_bar')) return
    const bar = doc.createElement('div')
    bar.id = '__eid_bar'
    const grip = doc.createElement('div')
    grip.className = 'grip'
    const btns = doc.createElement('div')
    btns.className = 'btns'
    btns.appendChild(button('最小化', 'min', () => ipcRenderer.send('win:min')))
    btns.appendChild(button('最大化', 'max', () => ipcRenderer.send('win:max')))
    btns.appendChild(button('关闭', 'close', () => ipcRenderer.send('win:close'), 'cl'))
    bar.appendChild(grip)
    bar.appendChild(btns)
    doc.documentElement.appendChild(bar)
  }

  function curtain(doc) {
    try {
      if (sessionStorage.getItem('__eid_transition') !== '1') return
      if (doc.getElementById('__eid_curtain')) return
      var cover = doc.createElement('div')
      cover.id = '__eid_curtain'
      var ring = doc.createElement('div')
      ring.className = 'ring'
      cover.appendChild(ring)
      doc.documentElement.appendChild(cover)
      setTimeout(function () { fade(doc) }, 4000)
    } catch (e) { /* ignore */ }
  }

  function fade(doc) {
    var cover = doc.getElementById('__eid_curtain')
    if (!cover) return
    cover.style.opacity = '0'
    setTimeout(function () { if (cover.parentNode) cover.parentNode.removeChild(cover) }, 260)
    try { sessionStorage.removeItem('__eid_transition') } catch (e) { /* ignore */ }
  }

  function boot() {
    const doc = document
    if (!doc || !doc.documentElement) return false
    ensureStyle(doc)
    ensureBar(doc)
    return true
  }

  if (!boot()) {
    const timer = setInterval(() => { if (boot()) clearInterval(timer) }, 20)
    setTimeout(() => clearInterval(timer), 8000)
  }


  // 一次性诊断：把对话页几个候选容器的真实位置打出来
  setTimeout(function () {
    try {
      var sels = ['main', '#content', '[data-slot="resizable-panel"]', '[data-eid="chat"]', '[data-slot="message-scroller"]', 'main nav'];
      var out = [];
      sels.forEach(function (s) {
        var el = document.querySelector(s);
        if (!el) { out.push(s + '=none'); return; }
        var r = el.getBoundingClientRect();
        out.push(s + '=' + Math.round(r.left) + ',' + Math.round(r.top) + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
      });
      console.log('__eid_rects ' + out.join(' | '));
      var layer = document.querySelector('.__eid_chat');
      if (layer) { var lr = layer.getBoundingClientRect(); console.log('__eid_layer chat=' + Math.round(lr.left) + ',' + Math.round(lr.top) + ' ' + Math.round(lr.width) + 'x' + Math.round(lr.height) + ' bg=' + getComputedStyle(layer).backgroundImage.slice(0, 50)); } else { console.log('__eid_layer MISSING'); }
    } catch (e) { console.log('__eid_rects FAIL ' + e); }
  }, 7000);
  // 一次性诊断：主题接口能不能读、底层容器在不在
  setTimeout(function () {
    fetch('/api/local/theme').then(function (r) { return r.text(); }).then(function (text) {
      var back = document.getElementById('__eid_backdrop');
      console.log('__eid_probe_theme ok len=' + text.length + ' backdrop=' + !!back +
        ' layers=' + (back ? back.children.length : 0) +
        ' first=' + (back && back.children[0] ? getComputedStyle(back.children[0]).backgroundImage.slice(0, 60) : 'none') +
        ' rect=' + (back && back.children[0] ? JSON.stringify(back.children[0].getBoundingClientRect()) : 'none'));
    }).catch(function (e) { console.log('__eid_probe_theme FAIL ' + e); });
  }, 6000);

  // 样式或顶栏被页面重建时补回来
  setInterval(() => {
    if (!document || !document.documentElement) return
    ensureStyle(document)
    ensureBar(document)
  }, 600)
})()
// 一进软件就同步图标：不等页面渲染，路由一变就告诉主进程。
;(function () {
  function currentCharacter() {
    const m = /^\/conversation\/([^/?#]+)/.exec(location.pathname)
    return m ? decodeURIComponent(m[1]) : null
  }
  function send() {
    try { ipcRenderer.send('eidolon:character', currentCharacter()) } catch { /* ignore */ }
  }
  for (const name of ['pushState', 'replaceState']) {
    const original = history[name]
    history[name] = function (...args) {
      const result = original.apply(this, args)
      send()
      return result
    }
  }
  window.addEventListener('popstate', send)
  window.addEventListener('DOMContentLoaded', send)
  send()
})()
