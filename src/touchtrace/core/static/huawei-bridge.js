// A manual upload replaces iOS Shortcuts during Huawei viewport calibration.
(function () {
  const panel = document.createElement('div');
  panel.id = 'huawei-upload';
  panel.hidden = true;
  panel.style.cssText = 'position:fixed;bottom:18px;left:12px;right:12px;z-index:100;background:#212026;color:#efece7;padding:12px;border:1px solid #d4511a;border-radius:12px;font:14px system-ui;text-align:center';
  const label = document.createElement('label');
  label.textContent = '上传校准截图 / Upload calibration screenshot';
  const input = document.createElement('input');
  input.type = 'file'; input.accept = 'image/png,image/jpeg';
  input.style.cssText = 'display:block;max-width:100%;margin:8px auto';
  const status = document.createElement('div');
  label.appendChild(input); panel.append(label, status); document.body.appendChild(panel);
  // The shared bridge listens on body.touchstart; selecting a file must not
  // count as a mechanical calibration touch or prevent the file picker.
  ['touchstart', 'click'].forEach(event => panel.addEventListener(event, e => e.stopPropagation()));
  input.onchange = async () => {
    const file = input.files[0];
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) {
      status.textContent = '截图超过 10 MiB，请使用普通 PNG/JPEG 截图。'; return;
    }
    input.disabled = true; status.textContent = '上传中…';
    try {
      const r = await fetch('/api/bridge/screenshot', {method: 'POST', headers: {'Content-Type': file.type || 'application/octet-stream'}, body: file});
      const result = await r.json();
      if (!r.ok) throw new Error(result.error || `HTTP ${r.status}`);
      status.textContent = '上传成功，请在电脑上点击「测量」。';
    } catch (error) {
      status.textContent = `上传失败：${error.message}。请在电脑上重新进入「定位屏幕」步骤后重试。`;
    } finally { input.disabled = false; input.value = ''; }
  };
  // Read the already-rendered phase; no second state poll or independent
  // device-info publication can race the existing phone bridge.
  const phase = document.getElementById('phase-label');
  const update = () => { panel.hidden = !document.body.classList.contains('mode-calibrate') || phase.textContent !== 'screenshot_cal'; };
  new MutationObserver(update).observe(document.body, {attributes: true, attributeFilter: ['class']});
  new MutationObserver(update).observe(phase, {childList: true, characterData: true, subtree: true});
  update();
})();
