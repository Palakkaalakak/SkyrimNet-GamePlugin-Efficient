"""Claude-only policy for the bundled MultiProxy. Store only explicit opt-in."""

import re

KEY = 'efficient_other_providers_enabled'
BLOCKED = 'Other providers are off. Open Providers and select Enable other providers to use them.'


def enabled(config):
    return config.get(KEY) is True


def claude_model(value, service_id):
    return bool(isinstance(value, str) and re.fullmatch(r'claude-[a-z0-9][a-z0-9.-]*', value)
                and service_id(value) == 'claude')


def models(values, service_id):
    return [value for value in values if claude_model(value, service_id)]


def blocked_path(path):
    if path in {'/config/efficient-provider-mode', '/config/claude-models'}:
        return False
    return (path.startswith(('/config/local-models', '/config/own-provider', '/config/other-pcs',
                             '/config/voice', '/config/models-tab', '/config/benchmark', '/config/set-me-up',
                             '/quicktest/voice', '/voice/', '/v1/audio/', '/gradio_api/', '/tts/v1/', '/voices/v1/'))
            or path.startswith('/config/') and (path.endswith('-key') or path.endswith('-models')))


def panel(full):
    label = 'Use Claude only' if full else 'Enable other providers'
    state = 'Other providers are enabled.' if full else 'Claude only · other providers and their saved fallbacks are off.'
    value = 'false' if full else 'true'
    return f'''<div class="card"><p>{state}</p>
<button id="efficientProviderMode" type="button" onclick="efficientChangeProviders({value})">{label}</button>
<span id="efficientProviderError" role="status"></span></div>'''


SCRIPT = '''
async function efficientChangeProviders(enabled) {
  if (enabled && !window.confirm('Enable other providers? Existing non-Claude routes and backups can be used again.')) return;
  const button = document.getElementById('efficientProviderMode');
  button.disabled = true;
  try {
    const result = await fetch('/config/efficient-provider-mode', {
      method: 'POST', headers: {'Content-Type': 'application/json', 'X-MultiProxy': '1'},
      body: JSON.stringify({enabled})
    });
    if (!result.ok) throw new Error('not saved');
    window.location.hash = '#setup/claude';
    window.location.reload();
  } catch (_) {
    document.getElementById('efficientProviderError').textContent = 'Could not save. Try again.';
    button.disabled = false;
  }
}
'''
