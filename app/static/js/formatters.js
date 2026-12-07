window.MDD_FMT = {
  formatNumber(num) {
    if (num === null || num === undefined) return '0';
    return Number(num).toLocaleString('en-US');
  },

  calcPercent(part, total) {
    if (!total) return 0;
    const pct = Number(((part / total) * 100).toFixed(1));
    return Math.min(100, Math.max(0, pct));
  },

  parseContextNum(ctx) {
    if (ctx === null || ctx === undefined) return 0;
    if (typeof ctx === 'number') return ctx;
    const clean = String(ctx).replace(/[,KkMm]/g, '').trim();
    const val = Number(clean);
    if (isNaN(val)) return 0;
    const upper = String(ctx).toUpperCase();
    if (upper.includes('M')) return val * 1000000;
    if (upper.includes('K')) return val * 1000;
    return val;
  },

  formatContext(ctx) {
    const num = this.parseContextNum(ctx);
    if (!num) return '-';
    if (num >= 1000000) {
      const m = num / 1000000;
      return (m % 1 === 0 ? m : m.toFixed(1)) + 'M';
    }
    if (num >= 1000) {
      const k = num / 1000;
      return (k % 1 === 0 ? k : k.toFixed(1)) + 'K';
    }
    return String(num);
  },

  formatLatency(sec) {
    if (sec === null || sec === undefined || isNaN(sec)) return '--';
    const s = Number(sec);
    if (s < 1) {
      return Math.round(s * 1000) + ' ms';
    }
    return s.toFixed(2) + ' s';
  },

  formatAgo(sec) {
    if (sec === null || sec === undefined || isNaN(sec)) return '--';
    const s = Number(sec);
    if (s < 60) return Math.round(s) + 's';
    if (s < 3600) return Math.round(s / 60) + 'm';
    return Math.round(s / 3600) + 'h';
  },

  todayDateStr() {
    const d = new Date();
    const yyyy = d.getFullYear();
    const mm = String(d.getMonth() + 1).padStart(2, '0');
    const dd = String(d.getDate()).padStart(2, '0');
    return `${yyyy}-${mm}-${dd}`;
  },

  stepDateStr(baseDateStr, delta) {
    const parts = (baseDateStr || this.todayDateStr()).split('-').map(Number);
    const d = new Date(parts[0], parts[1] - 1, parts[2] + (delta || 0));
    const yyyy = d.getFullYear();
    const mm = String(d.getMonth() + 1).padStart(2, '0');
    const dd = String(d.getDate()).padStart(2, '0');
    return `${yyyy}-${mm}-${dd}`;
  },

  limitBadges(m) {
    if (!m) return [];
    const badges = [];
    if (m.rpd_limit) badges.push(this.formatNumber(m.rpd_limit) + ' RPD');
    if (m.rpm_limit) badges.push(this.formatNumber(m.rpm_limit) + ' RPM');
    if (m.itpm_limit) badges.push(this.formatNumber(m.itpm_limit) + ' ITPM');
    if (m.tpm_limit) badges.push(this.formatNumber(m.tpm_limit) + ' TPM');
    return badges;
  },

  capabilityBadges(caps) {
    if (!caps) return [];
    if (Array.isArray(caps)) return caps;
    const list = [];
    ['tools', 'vision', 'reasoning', 'structured_outputs'].forEach(k => {
      if (caps[k]) list.push(k);
    });
    return list;
  },

  buildCurlSnippet(origin, modelId, tokenKey) {
    const host = origin || window.location.origin;
    const key = tokenKey || '<YOUR_API_KEY>';
    const model = modelId || 'gpt-4o';
    return `curl -s -X POST "${host}/v1/chat/completions" \\
  -H "Authorization: Bearer ${key}" \\
  -H "Content-Type: application/json" \\
  -d '{
    "model": "${model}",
    "messages": [{"role": "user", "content": "Hello!"}]
  }'`;
  },

  downloadCsv(filename, headers, rows) {
    const escapedHeaders = headers.map(h => `"${String(h).replace(/"/g, '""')}"`).join(',');
    const csvLines = rows.map(r => 
      r.map(cell => `"${String(cell !== null && cell !== undefined ? cell : '').replace(/"/g, '""')}"`).join(',')
    );
    const csvContent = [escapedHeaders, ...csvLines].join('\r\n');
    const blob = new Blob(['\uFEFF' + csvContent], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.setAttribute('href', url);
    link.setAttribute('download', filename || 'export.csv');
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }
};
