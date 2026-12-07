window.MDD_API = (() => {
  const _controllers = new Map();

  async function request(url, { method = 'GET', body, abortKey } = {}) {
    if (abortKey) {
      if (_controllers.has(abortKey)) {
        _controllers.get(abortKey).abort();
      }
    }

    const controller = new AbortController();
    if (abortKey) {
      _controllers.set(abortKey, controller);
    }

    const headers = {
      'Accept': 'application/json'
    };

    const opts = {
      method,
      headers,
      signal: controller.signal
    };

    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }

    try {
      const res = await fetch(url, opts);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        throw new Error(data.error || data.detail || ('HTTP ' + res.status));
      }
      return data;
    } finally {
      if (abortKey && _controllers.get(abortKey) === controller) {
        _controllers.delete(abortKey);
      }
    }
  }

  function qs(obj) {
    if (!obj) return '';
    const params = new URLSearchParams();
    Object.entries(obj).forEach(([k, v]) => {
      if (v !== null && v !== undefined && v !== '') {
        params.append(k, v);
      }
    });
    const str = params.toString();
    return str ? ('?' + str) : '';
  }

  return {
    status() {
      return request('/api/status', { abortKey: 'status' });
    },
    adaptive() {
      return request('/api/adaptive', { abortKey: 'adaptive' });
    },
    quotaMatrix() {
      return request('/api/quotas/matrix', { abortKey: 'quotaMatrix' });
    },
    syncQuotas() {
      return request('/api/quotas/sync', { method: 'POST' });
    },
    resetQuotaStates(payload) {
      return request('/api/quotas/reset-state', { method: 'POST', body: payload });
    },
    logs(params) {
      return request('/api/logs' + qs(params), { abortKey: 'logs' });
    },
    errors(params) {
      return request('/api/errors' + qs(params), { abortKey: 'errors' });
    },
    clearErrors() {
      return request('/api/errors', { method: 'DELETE' });
    },
    clearAllLogs() {
      return request('/api/logs', { method: 'DELETE' });
    },
    routingLogs(params) {
      return request('/api/routing-logs' + qs(params), { abortKey: 'routingLogs' });
    },
    trace(requestId) {
      return request('/api/trace/' + encodeURIComponent(requestId), { abortKey: 'trace' });
    },
    usage({ days, date } = {}) {
      if (date) {
        return request('/api/usage?date=' + encodeURIComponent(date), { abortKey: 'usage' });
      }
      const d = days !== undefined ? days : 7;
      return request('/api/usage?days=' + encodeURIComponent(d), { abortKey: 'usage' });
    },
    modelDetail(modelId) {
      return request('/api/model/' + encodeURIComponent(modelId), { abortKey: 'modelDetail' });
    },
    modelRaw(modelId) {
      return request('/api/model-raw/' + encodeURIComponent(modelId), { abortKey: 'modelRaw' });
    },
    playground(payload) {
      return request('/api/playground', { method: 'POST', body: payload });
    },
    createChannel(payload) {
      return request('/api/channels', { method: 'POST', body: payload });
    },
    updateChannel(id, payload) {
      return request('/api/channels/' + encodeURIComponent(id), { method: 'PUT', body: payload });
    },
    toggleChannel(id) {
      return request('/api/channels/' + encodeURIComponent(id) + '/toggle', { method: 'POST' });
    },
    deleteChannel(id) {
      return request('/api/channels/' + encodeURIComponent(id), { method: 'DELETE' });
    },
    testChannel(id) {
      return request('/api/channels/' + encodeURIComponent(id) + '/test', { method: 'POST' });
    },
    tokens() {
      return request('/api/tokens', { abortKey: 'tokens' });
    },
    createToken(payload) {
      return request('/api/tokens', { method: 'POST', body: payload });
    },
    toggleToken(id) {
      return request('/api/tokens/' + encodeURIComponent(id) + '/toggle', { method: 'POST' });
    },
    deleteToken(id) {
      return request('/api/tokens/' + encodeURIComponent(id), { method: 'DELETE' });
    },
    settings() {
      return request('/api/settings', { abortKey: 'settings' });
    },
    saveSettings(payload) {
      return request('/api/settings', { method: 'PUT', body: payload });
    },
    resetCircuits() {
      return request('/api/system/reset-circuits', { method: 'POST' });
    },
    clearCache() {
      return request('/api/system/clear-cache', { method: 'POST' });
    },
    rebuildRegistry() {
      return request('/api/system/rebuild-registry', { method: 'POST' });
    },
    pruneLogs(days) {
      const d = days !== undefined ? days : 7;
      return request('/api/system/prune-logs?days=' + encodeURIComponent(d), { method: 'POST' });
    }
  };
})();
