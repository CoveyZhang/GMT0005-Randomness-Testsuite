(() => {
  const state = {
    info: null,
    standard: '2021',
    presetId: '20k',
    sourceMode: 'upload',
    uploadId: null,
    uploadName: null,
    quickMode: 'bits',
    quickStandard: '2021',
    activeJobId: null,
    pollTimer: null,
    currentReport: null,
    currentReportJobId: null,
    selectedItemKey: null,
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  function esc(s) {
    return String(s ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function fmtBytes(n) {
    if (n < 1024) return `${n} B`;
    if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
    if (n < 1024 ** 3) return `${(n / 1024 ** 2).toFixed(2)} MB`;
    return `${(n / 1024 ** 3).toFixed(2)} GB`;
  }

  async function apiJson(url, opts = {}) {
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.error || `请求失败 (${res.status})`);
    return data;
  }

  // ---- Tabs ----
  $$('.tab').forEach((btn) => {
    btn.addEventListener('click', () => {
      $$('.tab').forEach((b) => b.classList.remove('active'));
      $$('.tab-panel').forEach((p) => p.classList.remove('active'));
      btn.classList.add('active');
      $(`#tab-${btn.dataset.tab}`).classList.add('active');
      if (btn.dataset.tab === 'history') loadHistory();
    });
  });

  // ---- Source mode ----
  $$('#source-mode-group .seg').forEach((btn) => {
    btn.addEventListener('click', () => {
      $$('#source-mode-group .seg').forEach((b) => b.classList.remove('active'));
      btn.classList.add('active');
      state.sourceMode = btn.dataset.mode;
      ['upload', 'local', 'demo'].forEach((m) => {
        $(`#src-${m}`).classList.toggle('hidden', m !== state.sourceMode);
      });
    });
  });

  // ---- Upload ----
  async function uploadFile(file) {
    if (!file) return;
    const status = $('#upload-status');
    status.classList.remove('hidden');
    status.textContent = `正在上传 ${file.name} (${fmtBytes(file.size)})...`;
    try {
      const data = await apiJson(`/api/upload?filename=${encodeURIComponent(file.name)}`, {
        method: 'POST',
        body: file,
      });
      state.uploadId = data.upload_id;
      state.uploadName = data.filename;
      const ins = await apiJson('/api/inspect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          upload_id: state.uploadId,
          preset_id: state.presetId,
          format: $('#opt-format').value,
        }),
      });
      status.innerHTML = `已加载 <strong>${esc(data.filename)}</strong>（${fmtBytes(data.size)}，识别为 ${esc(ins.resolved_format)}），按当前规格包含 <strong>${ins.available_samples.toLocaleString()}</strong> 个完整样本。`;
    } catch (e) {
      state.uploadId = null;
      status.textContent = `上传失败：${e.message}`;
    }
  }

  $('#file-input').addEventListener('change', (e) => uploadFile(e.target.files[0]));
  const dz = $('#dropzone');
  dz.addEventListener('dragover', (e) => { e.preventDefault(); dz.classList.add('dragover'); });
  dz.addEventListener('dragleave', () => dz.classList.remove('dragover'));
  dz.addEventListener('drop', (e) => {
    e.preventDefault();
    dz.classList.remove('dragover');
    if (e.dataTransfer.files[0]) uploadFile(e.dataTransfer.files[0]);
  });

  // ---- Local path pick & inspect ----
  async function inspectLocalPath() {
    const lp = $('#local-path').value.trim();
    const el = $('#local-status');
    if (!lp) { el.textContent = '请先选择或输入路径。'; return; }
    el.textContent = '正在扫描...';
    try {
      const ins = await apiJson('/api/inspect', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          local_path: lp,
          preset_id: state.presetId,
          format: $('#opt-format').value,
        }),
      });
      el.innerHTML = `路径有效（${esc(ins.resolved_format)}），按当前规格包含 <strong>${ins.available_samples.toLocaleString()}</strong> 个完整样本。`;
    } catch (e) {
      el.textContent = `检查失败：${e.message}`;
    }
  }

  async function pickLocalPath(mode) {
    const btnDir = $('#btn-pick-dir');
    const btnFile = $('#btn-pick-file');
    const el = $('#local-status');
    btnDir.disabled = true;
    btnFile.disabled = true;
    el.textContent = mode === 'dir' ? '正在打开系统文件夹选择窗口...' : '正在打开系统文件选择窗口...';
    try {
      const data = await apiJson('/api/browse', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          mode,
          initial_dir: $('#local-path').value.trim(),
        }),
      });
      if (data.cancelled || !data.path) {
        el.textContent = '已取消选择。';
        return;
      }
      $('#local-path').value = data.path;
      await inspectLocalPath();
    } catch (e) {
      el.textContent = `打开失败：${e.message}`;
    } finally {
      btnDir.disabled = false;
      btnFile.disabled = false;
    }
  }

  $('#btn-pick-dir').addEventListener('click', () => pickLocalPath('dir'));
  $('#btn-pick-file').addEventListener('click', () => pickLocalPath('file'));
  $('#btn-inspect-local').addEventListener('click', inspectLocalPath);

  // ---- Demo generator ----
  $('#btn-gen-demo').addEventListener('click', async () => {
    const el = $('#demo-status');
    const samples = parseInt($('#demo-samples').value, 10) || 200;
    const biased = $('#demo-type').value === 'biased';
    el.textContent = '正在生成样本文件...';
    try {
      const data = await apiJson('/api/demo', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ preset_id: state.presetId, samples, biased }),
      });
      state.uploadId = data.upload_id;
      state.uploadName = data.filename;
      el.innerHTML = `已生成 <strong>${esc(data.filename)}</strong>（${fmtBytes(data.size)}），可直接点击下方“开始随机性检测”。`;
    } catch (e) {
      el.textContent = `生成失败：${e.message}`;
    }
  });

  // ---- Standard version & Presets ----
  $$('#std-mode-group .seg').forEach((btn) => {
    btn.addEventListener('click', () => {
      state.standard = btn.dataset.std;
      $$('#std-mode-group .seg').forEach((b) => b.classList.toggle('active', b.dataset.std === state.standard));
      state.presetId = state.standard === '2012' ? '2012-1m' : '20k';
      const is2012 = state.standard === '2012';
      $('#opt-alpha-t').disabled = is2012;
      $('#alpha-t-note').textContent = is2012 ? '，2012版无' : '';
      renderPresets();
      renderTaskCheckboxes();
    });
  });

  function renderPresets() {
    const grid = $('#preset-grid');
    grid.innerHTML = '';
    const ids = state.standard === '2012' ? ['2012-1m'] : ['20k', '1m', '100m'];
    ids.forEach((pid) => {
      const p = state.info.presets[pid];
      const card = document.createElement('div');
      card.className = `preset-card ${pid === state.presetId ? 'active' : ''}`;
      card.innerHTML = `
        <div class="preset-title">${p.sample_bits.toLocaleString()} bit（${esc(p.table_ref)}）</div>
        <div class="preset-meta">${p.method_count} 种方法 · ${p.item_count} 个检测项 · 单样本 ${fmtBytes(p.sample_bytes)}${p.has_uniformity ? '' : ' · 仅判定通过率'}</div>
      `;
      card.addEventListener('click', () => {
        state.presetId = pid;
        renderPresets();
        renderTaskCheckboxes();
      });
      grid.appendChild(card);
    });
  }

  function renderTaskCheckboxes() {
    const p = state.info.presets[state.presetId];
    const box = $('#task-checkboxes');
    box.innerHTML = '';
    p.tasks.forEach((t) => {
      const lbl = document.createElement('label');
      lbl.innerHTML = `<input type="checkbox" value="${esc(t.key)}" checked> <span>${esc(t.section)} ${esc(t.method)}${t.param !== '—' ? ` (${esc(t.param)})` : ''}</span>`;
      box.appendChild(lbl);
    });
  }

  $('#btn-check-all').addEventListener('click', () => $$('#task-checkboxes input').forEach((c) => { c.checked = true; }));
  $('#btn-uncheck-all').addEventListener('click', () => $$('#task-checkboxes input').forEach((c) => { c.checked = false; }));

  // ---- Start / Poll / Cancel Job ----
  $('#btn-start').addEventListener('click', async () => {
    const errEl = $('#start-error');
    errEl.textContent = '';

    const allChecks = $$('#task-checkboxes input');
    const checked = allChecks.filter((c) => c.checked).map((c) => c.value);
    if (checked.length === 0) {
      errEl.textContent = '请至少勾选一个检测项目。';
      return;
    }

    const payload = {
      standard: state.standard,
      preset_id: state.presetId,
      sample_count: $('#opt-samples').value.trim() || null,
      format: $('#opt-format').value,
      bit_order: $('#opt-bit-order').value,
      alpha: parseFloat($('#opt-alpha').value),
      alpha_t: parseFloat($('#opt-alpha-t').value),
      workers: $('#opt-workers').value.trim() || null,
      only_tasks: checked.length === allChecks.length ? null : checked,
    };

    if (state.sourceMode === 'local') {
      payload.local_path = $('#local-path').value.trim();
      if (!payload.local_path) { errEl.textContent = '请填写本机文件或目录路径。'; return; }
    } else {
      if (!state.uploadId) {
        errEl.textContent = state.sourceMode === 'demo' ? '请先点击“生成并加载样本”。' : '请先上传待检文件。';
        return;
      }
      payload.upload_id = state.uploadId;
      payload.source_label = state.uploadName;
    }

    try {
      const job = await apiJson('/api/jobs', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      state.activeJobId = job.id;
      $('#btn-start').disabled = true;
      $('#btn-cancel').classList.remove('hidden');
      $('#progress-box').classList.remove('hidden');
      $('#progress-fill').style.width = '0%';
      $('#progress-text').textContent = '任务已启动...';
      $('#progress-eta').textContent = '';
      pollJob(job.id);
    } catch (e) {
      errEl.textContent = e.message;
    }
  });

  $('#btn-cancel').addEventListener('click', async () => {
    if (!state.activeJobId) return;
    await apiJson(`/api/jobs/${state.activeJobId}/cancel`, { method: 'POST' }).catch(() => {});
  });

  function pollJob(jid) {
    if (state.pollTimer) clearTimeout(state.pollTimer);
    const tick = async () => {
      try {
        const j = await apiJson(`/api/jobs/${jid}`);
        const pct = j.total > 0 ? Math.min(100, (j.done / j.total) * 100) : 0;
        $('#progress-fill').style.width = `${pct.toFixed(1)}%`;
        $('#progress-text').textContent = `已完成 ${j.done.toLocaleString()} / ${j.total.toLocaleString()} 个样本（${pct.toFixed(1)}%）`;
        const rate = j.elapsed_sec > 0 ? j.done / j.elapsed_sec : 0;
        const eta = rate > 0 && j.total > j.done ? (j.total - j.done) / rate : 0;
        $('#progress-eta').textContent = `已用 ${j.elapsed_sec.toFixed(2)}s${eta > 0 ? ` · 预计剩余 ${eta.toFixed(1)}s` : ''}`;

        if (j.status === 'running') {
          state.pollTimer = setTimeout(tick, 200);
          return;
        }
        $('#btn-start').disabled = false;
        $('#btn-cancel').classList.add('hidden');
        state.activeJobId = null;

        if (j.status === 'done' && j.report) {
          renderReport(j.id, j.report);
        } else if (j.status === 'cancelled') {
          $('#start-error').textContent = '任务已取消。';
        } else {
          $('#start-error').textContent = `检测失败：${j.error || '未知错误'}`;
        }
      } catch (e) {
        $('#btn-start').disabled = false;
        $('#btn-cancel').classList.add('hidden');
        $('#start-error').textContent = `轮询异常：${e.message}`;
      }
    };
    tick();
  }

  // ---- Charts ----
  function sparklineSvg(bins, expected) {
    const w = 104, h = 24;
    const mx = Math.max(...bins, expected * 1.25, 1);
    const bw = w / bins.length;
    const rects = bins.map((c, i) => {
      const bh = Math.max(0.8, (c / mx) * (h - 3));
      return `<rect x="${(i * bw + 1).toFixed(1)}" y="${(h - bh - 1).toFixed(1)}" width="${(bw - 2).toFixed(1)}" height="${bh.toFixed(1)}" rx="1" fill="#3b82f6"/>`;
    }).join('');
    const ey = h - (expected / mx) * (h - 3) - 1;
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}">${rects}<line x1="0" y1="${ey.toFixed(1)}" x2="${w}" y2="${ey.toFixed(1)}" stroke="#ef4444" stroke-width="0.9" stroke-dasharray="2,2"/></svg>`;
  }

  function renderDetailChart(item, report) {
    state.selectedItemKey = item.key;
    $('#detail-title').textContent = `Q_value 分布直方图：${item.label}`;
    $('#detail-sub').textContent = `条款 ${item.section} · ${item.param}`;

    const labels = ['[0,.1)', '[.1,.2)', '[.2,.3)', '[.3,.4)', '[.4,.5)', '[.5,.6)', '[.6,.7)', '[.7,.8)', '[.8,.9)', '[.9,1]'];
    const bins = item.q_bins;
    const expected = report.sample_count / bins.length;
    const mx = Math.max(...bins, expected * 1.3, 1);
    const W = 620, H = 175, padL = 34, padR = 14, padT = 22, padB = 28;
    const cw = W - padL - padR, ch = H - padT - padB;
    const bw = cw / bins.length;

    let bars = '';
    bins.forEach((c, i) => {
      const bh = (c / mx) * ch;
      const x = padL + i * bw + 6;
      const y = padT + ch - bh;
      const fill = item.uniformity_ok ? '#2563eb' : '#ef4444';
      bars += `
        <rect x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${(bw - 12).toFixed(1)}" height="${Math.max(1, bh).toFixed(1)}" rx="3" fill="${fill}" opacity="0.88"/>
        <text x="${(x + (bw - 12) / 2).toFixed(1)}" y="${(y - 5).toFixed(1)}" text-anchor="middle" font-size="11" fill="#334155" font-weight="600">${c}</text>
        <text x="${(x + (bw - 12) / 2).toFixed(1)}" y="${H - 9}" text-anchor="middle" font-size="10.5" fill="#64748b">${labels[i]}</text>
      `;
    });
    const ey = padT + ch - (expected / mx) * ch;
    const svg = `
      <svg viewBox="0 0 ${W} ${H}" style="width:100%;max-width:${W}px;height:auto;display:block">
        <line x1="${padL}" y1="${padT + ch}" x2="${W - padR}" y2="${padT + ch}" stroke="#cbd5e1" stroke-width="1"/>
        <line x1="${padL}" y1="${ey.toFixed(1)}" x2="${W - padR}" y2="${ey.toFixed(1)}" stroke="#dc2626" stroke-width="1.3" stroke-dasharray="4,3"/>
        <text x="${W - padR}" y="${(ey - 4).toFixed(1)}" text-anchor="end" font-size="10.5" fill="#dc2626">期望 s/10 = ${expected.toFixed(1)}</text>
        ${bars}
      </svg>
    `;
    $('#detail-chart').innerHTML = svg;

    const f6 = (v) => (v == null ? '—' : Number(v).toFixed(6));
    const single = report.sample_count === 1;
    $('#detail-stats').innerHTML = `
      <div><div class="ds-k">通过样本数</div><div class="ds-v">${item.pass_count} / ${item.valid_count}</div></div>
      <div><div class="ds-k">最低通过数</div><div class="ds-v">≥ ${item.min_pass}</div></div>
      <div><div class="ds-k">均匀性 P<sub>T</sub></div><div class="ds-v">${single ? '—' : f6(item.uniformity_pt)}</div></div>
      <div><div class="ds-k">卡方统计量 V</div><div class="ds-v">${single ? f6(item.first_stat) : f6(item.uniformity_v)}</div></div>
      <div><div class="ds-k">${single ? 'P_value' : '平均 P_value'}</div><div class="ds-v">${single ? f6(item.first_p) : f6(item.mean_p)}</div></div>
      <div><div class="ds-k">${single ? 'Q_value' : '平均 Q_value'}</div><div class="ds-v">${single ? f6(item.first_q) : f6(item.mean_q)}</div></div>
      <div><div class="ds-k">最小 P_value</div><div class="ds-v">${f6(item.min_p)}</div></div>
      <div><div class="ds-k">最大 P_value</div><div class="ds-v">${f6(item.max_p)}</div></div>
    `;

    $$('#result-tbody tr').forEach((tr) => {
      tr.classList.toggle('selected', tr.dataset.key === item.key);
    });
  }

  // ---- Report ----
  function renderReport(jobId, report) {
    state.currentReport = report;
    state.currentReportJobId = jobId;
    $('#report-area').classList.remove('hidden');

    const banner = $('#verdict-banner');
    banner.className = `verdict-banner ${report.passed ? 'pass' : 'fail'}`;
    $('#verdict-title').textContent = `${report.standard} · ${report.passed ? '通过（PASS）' : '未通过（FAIL）'}`;
    const alphaTxt = report.has_uniformity ? `α = ${report.alpha}，α_T = ${report.alpha_t}` : `α = ${report.alpha}（2012 版无均匀性判定）`;
    $('#verdict-sub').textContent = `通过检测项 ${report.passed_items} / ${report.total_items} · ${alphaTxt} · 耗时 ${report.elapsed_sec.toFixed(3)} 秒（${report.workers} 线程）`;

    $('#kpi-grid').innerHTML = `
      <div class="kpi-card"><div class="kpi-k">待检数据源</div><div class="kpi-v">${esc(report.source)}</div></div>
      <div class="kpi-card"><div class="kpi-k">检测规格</div><div class="kpi-v">${esc(report.preset_name)}</div></div>
      <div class="kpi-card"><div class="kpi-k">样本数量 × 长度</div><div class="kpi-v">${report.sample_count.toLocaleString()} × ${report.sample_bits.toLocaleString()} bit</div></div>
      <div class="kpi-card"><div class="kpi-k">最低通过阈值</div><div class="kpi-v">≥ ${report.min_pass} / ${report.sample_count}（${report.min_pass_exact}）</div></div>
    `;

    const wb = $('#warn-box');
    if (report.warnings && report.warnings.length) {
      wb.classList.remove('hidden');
      wb.innerHTML = `<strong>提示：</strong><ul>${report.warnings.map((w) => `<li>${esc(w)}</li>`).join('')}</ul>`;
    } else {
      wb.classList.add('hidden');
    }

    renderResultTable();
    const detailPanel = $('#detail-panel');
    if (report.has_uniformity) {
      detailPanel.classList.remove('hidden');
      const first = report.items.find((i) => !i.passed) || report.items[0];
      if (first) renderDetailChart(first, report);
    } else {
      detailPanel.classList.add('hidden');
    }
    $('#report-area').scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function renderResultTable() {
    const report = state.currentReport;
    if (!report) return;
    const onlyFail = $('#filter-failed').checked;
    const expected = report.sample_count / report.uniformity_bins;
    const tbody = $('#result-tbody');
    tbody.innerHTML = '';

    const items = onlyFail ? report.items.filter((i) => !i.passed) : report.items;
    if (!items.length) {
      tbody.innerHTML = '<tr><td colspan="9" class="muted">没有未通过的检测项。</td></tr>';
      return;
    }

    items.forEach((it, idx) => {
      const tr = document.createElement('tr');
      tr.className = `clickable ${it.key === state.selectedItemKey ? 'selected' : ''}`;
      tr.dataset.key = it.key;
      const prBadge = it.pass_rate_ok ? '<span class="badge b-ok">通过</span>' : '<span class="badge b-bad">未通过</span>';
      let uCell, sparkCell;
      if (!report.has_uniformity) {
        uCell = '<span class="badge b-na">2012版无</span>';
        sparkCell = '<span class="muted">—</span>';
      } else if (report.sample_count === 1) {
        uCell = '<span class="badge b-na">单样本</span>';
        sparkCell = sparklineSvg(it.q_bins, expected);
      } else {
        uCell = `<span class="mono">${it.uniformity_pt.toFixed(6)}</span> ${it.uniformity_ok ? '<span class="badge b-ok">通过</span>' : '<span class="badge b-bad">未通过</span>'}`;
        sparkCell = sparklineSvg(it.q_bins, expected);
      }
      const fBadge = it.passed ? '<span class="badge b-ok">通过</span>' : '<span class="badge b-bad">未通过</span>';

      tr.innerHTML = `
        <td>${idx + 1}</td>
        <td>${esc(it.section)}</td>
        <td class="left">${esc(it.label)}</td>
        <td>${esc(it.param)}</td>
        <td class="mono">${it.pass_count} / ${it.valid_count}</td>
        <td><span class="mono">${(it.pass_rate * 100).toFixed(2)}%</span> ${prBadge}</td>
        <td>${uCell}</td>
        <td>${sparkCell}</td>
        <td>${fBadge}</td>
      `;
      if (report.has_uniformity) {
        tr.addEventListener('click', () => renderDetailChart(it, report));
      }
      tbody.appendChild(tr);
    });
  }

  $('#filter-failed').addEventListener('change', renderResultTable);

  $$('[data-export]').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (!state.currentReportJobId) return;
      window.location.href = `/api/jobs/${state.currentReportJobId}/export?format=${btn.dataset.export}`;
    });
  });

  // ---- Quick Single-Sample ----
  const C1_BITS = '11001100000101010110110001001100111000000000001001001101010100010001001111010110100000001101011111001100111001101101100010110010';
  const C2_BITS = '1100100100001111110110101010001000100001011010001100001000110100110001001100011001100010100010111000';

  function setQuickMode(mode) {
    state.quickMode = mode;
    $$('#quick-mode-group .seg').forEach((b) => b.classList.toggle('active', b.dataset.qmode === mode));
  }
  $$('#quick-mode-group .seg').forEach((b) => b.addEventListener('click', () => setQuickMode(b.dataset.qmode)));
  $$('#quick-std-group .seg').forEach((b) => b.addEventListener('click', () => {
    state.quickStandard = b.dataset.qstd;
    $$('#quick-std-group .seg').forEach((x) => x.classList.toggle('active', x.dataset.qstd === state.quickStandard));
  }));
  $('#btn-fill-c1').addEventListener('click', () => { setQuickMode('bits'); $('#quick-input').value = C1_BITS; });
  $('#btn-fill-c2').addEventListener('click', () => { setQuickMode('bits'); $('#quick-input').value = C2_BITS; });
  $('#btn-fill-clear').addEventListener('click', () => { $('#quick-input').value = ''; });
  $('#btn-fill-rand').addEventListener('click', () => {
    setQuickMode('hex');
    const arr = new Uint8Array(2500);
    crypto.getRandomValues(arr);
    $('#quick-input').value = Array.from(arr, (b) => b.toString(16).padStart(2, '0')).join('');
  });

  $('#btn-quick-run').addEventListener('click', async () => {
    const err = $('#quick-error');
    err.textContent = '';
    const seq = $('#quick-input').value.trim();
    if (!seq) { err.textContent = '请输入比特串或十六进制数据。'; return; }
    try {
      const res = await apiJson('/api/quick', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          sequence: seq,
          mode: state.quickMode,
          standard: state.quickStandard,
          alpha: parseFloat($('#quick-alpha').value) || 0.01,
        }),
      });
      $('#quick-result').classList.remove('hidden');
      $('#quick-summary').innerHTML = `${esc(res.standard_label)} 快速检测：${res.passed ? '<span class="badge b-ok">通过</span>' : '<span class="badge b-bad">未通过</span>'} （${res.passed_items} / ${res.total_items}）`;
      $('#quick-meta').textContent = `长度 ${res.n_bits.toLocaleString()} bit（0: ${res.zeros.toLocaleString()}, 1: ${res.ones.toLocaleString()}）· 耗时 ${res.elapsed_ms} ms`;
      $('#quick-tbody').innerHTML = res.items.map((it) => {
        const pTxt = (it.p_value1 != null && it.p_value2 != null)
          ? `${it.p_value.toFixed(6)} <span class="muted">(${it.p_value1.toFixed(4)} / ${it.p_value2.toFixed(4)})</span>`
          : it.p_value.toFixed(6);
        const qTxt = it.q_value == null ? '<span class="muted">—</span>' : it.q_value.toFixed(6);
        return `
        <tr>
          <td>${esc(it.section)}</td>
          <td class="left">${esc(it.label)}</td>
          <td>${esc(it.param)}</td>
          <td class="mono">${it.stat.toFixed(6)}</td>
          <td class="mono">${pTxt}</td>
          <td class="mono">${qTxt}</td>
          <td>${it.passed ? '<span class="badge b-ok">PASS</span>' : '<span class="badge b-bad">FAIL</span>'}</td>
        </tr>
      `;
      }).join('');
    } catch (e) {
      err.textContent = e.message;
    }
  });

  // ---- History ----
  async function loadHistory() {
    const tbody = $('#history-tbody');
    try {
      const { jobs } = await apiJson('/api/jobs');
      if (!jobs.length) {
        tbody.innerHTML = '<tr><td colspan="8" class="muted">暂无检测记录</td></tr>';
        return;
      }
      tbody.innerHTML = jobs.map((j) => {
        let st = '<span class="badge b-run">运行中</span>';
        if (j.status === 'done') st = j.passed ? '<span class="badge b-ok">通过</span>' : '<span class="badge b-bad">未通过</span>';
        else if (j.status === 'error') st = '<span class="badge b-bad">错误</span>';
        else if (j.status === 'cancelled') st = '<span class="badge b-na">已取消</span>';
        return `
          <tr>
            <td class="mono">${esc(j.created_at)}</td>
            <td class="left">${esc(j.source_label)}</td>
            <td>${esc(j.preset_id)}</td>
            <td class="mono">${j.sample_count != null ? j.sample_count : `${j.done}/${j.total}`}</td>
            <td class="mono">${j.passed_items != null ? `${j.passed_items}/${j.total_items}` : '—'}</td>
            <td class="mono">${j.elapsed_sec.toFixed(2)}s</td>
            <td>${st}</td>
            <td>${j.status === 'done' ? `<button class="link-btn" data-open-job="${esc(j.id)}">查看报告</button>` : '—'}</td>
          </tr>
        `;
      }).join('');
      $$('[data-open-job]').forEach((b) => {
        b.addEventListener('click', async () => {
          const data = await apiJson(`/api/jobs/${b.dataset.openJob}`);
          if (data.report) {
            $$('.tab')[0].click();
            renderReport(data.id, data.report);
          }
        });
      });
    } catch (e) {
      tbody.innerHTML = `<tr><td colspan="8" class="error-text">${esc(e.message)}</td></tr>`;
    }
  }
  $('#btn-refresh-history').addEventListener('click', loadHistory);

  // ---- Self-check & Spec ----
  $('#btn-self-check').addEventListener('click', async () => {
    const out = $('#verify-output');
    out.classList.remove('hidden');
    out.innerHTML = '<p class="muted">正在运行校验...</p>';
    try {
      const data = await apiJson('/api/verify');
      const rows = data.checks.map((c) => `
        <tr>
          <td>${esc(c.ref)}</td>
          <td class="left">${esc(c.name)}</td>
          <td class="mono">${c.got_p.toFixed(6)}</td>
          <td class="mono">${c.exp_p.toFixed(6)}</td>
          <td class="mono">${c.got_q.toFixed(6)}</td>
          <td class="mono">${c.exp_q.toFixed(6)}</td>
          <td>${c.ok ? '<span class="badge b-ok">PASS</span>' : '<span class="badge b-bad">FAIL</span>'}</td>
        </tr>
      `).join('');
      out.innerHTML = `
        <p><strong>${data.passed ? '<span class="badge b-ok">全部通过</span>' : '<span class="badge b-bad">存在偏差</span>'}</strong>（${data.count} 组标准向量校验完成）</p>
        <div class="table-wrap"><table class="data-table">
          <thead><tr><th>示例</th><th class="left">检测项目</th><th>实测 P</th><th>标准 P</th><th>实测 Q</th><th>标准 Q</th><th>结果</th></tr></thead>
          <tbody>${rows}</tbody>
        </table></div>
        <p class="muted-line">${esc(data.note)}</p>
      `;
    } catch (e) {
      out.innerHTML = `<p class="error-text">${esc(e.message)}</p>`;
    }
  });

  function renderSpecTables() {
    const wrap = $('#spec-presets-wrap');
    wrap.innerHTML = ['20k', '1m', '100m', '2012-1m'].map((pid) => {
      const p = state.info.presets[pid];
      const rows = p.tasks.map((t, i) => `
        <tr><td>${i + 1}</td><td>${esc(t.section)}</td><td class="left">${esc(t.method)}</td><td>${esc(t.param)}</td><td class="left">${t.items.map(esc).join('、')}</td></tr>
      `).join('');
      return `
        <h3 style="font-size:14px;margin:14px 0 8px;">${esc(p.name)}（共 ${p.item_count} 个独立检测项）</h3>
        <div class="table-wrap"><table class="data-table">
          <thead><tr><th>#</th><th>条款</th><th class="left">方法</th><th>参数</th><th class="left">独立检测项</th></tr></thead>
          <tbody>${rows}</tbody>
        </table></div>
      `;
    }).join('');
  }

  // ---- Init ----
  async function init() {
    try {
      state.info = await apiJson('/api/info');
      $('#cpu-hint').textContent = `检测到 ${state.info.cpu_count} 个逻辑 CPU 核心（C11 内核多线程加速）`;
      renderPresets();
      renderTaskCheckboxes();
      renderSpecTables();
    } catch (e) {
      $('#start-error').textContent = `初始化失败：${e.message}`;
    }
  }
  init();
})();
