const API = 'http://localhost:8765/api';

async function init() {
  const statusEl = document.getElementById('status');
  const todayEl  = document.getElementById('today-count');
  const queueEl  = document.getElementById('queue-count');

  // Check queue size
  const { capture_queue: queue = [] } = await chrome.storage.local.get('capture_queue');
  queueEl.textContent = queue.length;

  // Check server & get today's count
  try {
    const today = new Date().toISOString().slice(0, 10);
    const resp = await fetch(`${API}/review/daily?date=${today}`, { signal: AbortSignal.timeout(2000) });
    if (!resp.ok) throw new Error();
    const data = await resp.json();
    todayEl.textContent = data.length;
    statusEl.textContent = '✓ 服务运行中';
    statusEl.className = 'status ok';
  } catch (_e) {
    todayEl.textContent = '—';
    statusEl.textContent = '✗ 服务未启动';
    statusEl.className = 'status err';
  }
}

init();
