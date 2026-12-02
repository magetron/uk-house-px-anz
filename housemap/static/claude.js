// Claude Code in a terminal on the right (as in Banker): xterm.js over a websocket to terminal.py.
(() => {
  const term = new Terminal({fontFamily: '"Cascadia Mono", Consolas, monospace', fontSize: 13, cursorBlink: true});
  const fit = new FitAddon.FitAddon(), ended = document.getElementById('ended');
  term.loadAddon(fit);
  term.open(document.getElementById('term'));
  let ws = null;
  const live = () => ws && ws.readyState === WebSocket.OPEN;
  const sendSize = () => {
    const size = fit.proposeDimensions();
    if (!size || !size.cols || !size.rows) return;  // pane hidden: keep Claude's size until it's shown again
    fit.fit();
    if (live()) ws.send('r' + term.cols + ',' + term.rows);
  };
  function connect() {
    term.reset(); ended.hidden = true;
    ws = new WebSocket('ws://' + location.hostname + ':' + TERM_PORT + '/claude');
    ws.onopen = () => sendSize();
    ws.onmessage = e => term.write(e.data);
    ws.onclose = () => { ended.hidden = false; };
  }
  term.onData(d => { if (live()) ws.send('i' + d); });
  // The window has no right-click menu, so Ctrl+C copies selected text (with nothing selected it's still Claude's
  // interrupt) and Ctrl+V pastes.
  term.attachCustomKeyEventHandler(e => {
    if (e.type !== 'keydown' || !e.ctrlKey || e.shiftKey || e.altKey) return true;
    if (e.code === 'KeyC' && term.hasSelection()) {
      navigator.clipboard.writeText(term.getSelection());
      term.clearSelection();
      return false;
    }
    return e.code !== 'KeyV';
  });
  new ResizeObserver(sendSize).observe(document.getElementById('term'));
  ended.querySelector('button').onclick = connect;
  connect();

  // Hide or resize the pane; both are remembered.
  const claude = document.getElementById('claude'), grip = document.getElementById('grip'), toggle = document.getElementById('toggle');
  const remember = (k, v) => { try { localStorage.setItem('housemap.' + k, v); } catch (e) {} };
  const recall = k => { try { return localStorage.getItem('housemap.' + k); } catch (e) { return null; } };
  const setWidth = px => { claude.style.width = Math.max(320, Math.min(px, innerWidth - 700)) + 'px'; };
  const showClaude = show => {
    document.body.classList.toggle('no-claude', !show);
    toggle.textContent = tr(show ? 'Hide Claude' : 'Show Claude');   // tr: i18n.js
    remember('claudeHidden', show ? '' : '1');
    window.dispatchEvent(new Event('resize'));
    if (show) term.focus();
  };
  if (recall('claudeWidth')) setWidth(+recall('claudeWidth'));
  showClaude(!recall('claudeHidden'));
  toggle.onclick = () => showClaude(document.body.classList.contains('no-claude'));
  grip.addEventListener('pointerdown', e => {
    e.preventDefault();
    grip.setPointerCapture(e.pointerId);
    document.body.classList.add('dragging');
    const move = ev => setWidth(innerWidth - ev.clientX);
    grip.addEventListener('pointermove', move);
    grip.addEventListener('pointerup', () => {
      grip.removeEventListener('pointermove', move);
      document.body.classList.remove('dragging');
      remember('claudeWidth', claude.offsetWidth);
      window.dispatchEvent(new Event('resize'));
    }, {once: true});
  });
})();
