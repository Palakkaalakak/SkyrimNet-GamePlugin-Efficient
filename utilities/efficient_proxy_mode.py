"""Claude-only policy for the bundled MultiProxy. Store only explicit opt-in."""

import re

KEY = 'efficient_other_providers_enabled'
BLOCKED = 'Other providers are off. Open Advanced on the Claude for Skyrim VR dashboard and select Enable other providers to use them.'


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
    window.location.replace(window.location.pathname);
  } catch (_) {
    document.getElementById('efficientProviderError').textContent = 'Could not save. Try again.';
    button.disabled = false;
  }
}
'''


# Explicit task classes, not prompt heuristics. Unknown add-on jobs get Sonnet
# rather than risking their response contracts on a small model.
FAST_TASKS = frozenset({'action-evaluation', 'meta', 'decisions', 'memory-search',
                        'memory-recall-gate', 'dialogue-speaker-selector', 'universaltranslator',
                        'universal-translator', 'gamemaster-evaluation', 'vision'})


def family(task):
    return 'haiku' if str(task).lower().replace('_', '-') in FAST_TASKS else 'sonnet'


def economy_model(task, catalog):
    target = family(task)
    for tier in (target, 'sonnet' if target == 'haiku' else 'haiku'):
        for row in catalog:
            value = row.get('id') if isinstance(row, dict) else row[0] if isinstance(row, (tuple, list)) and row else None
            if isinstance(value, str) and re.fullmatch(r'claude-' + tier + r'-[a-z0-9.-]+', value):
                return value
    return 'claude-haiku-4-5-20251001' if target == 'haiku' else 'claude-sonnet-4-6'


def vr_dashboard():
    # This is a separate document, so none of MultiProxy's general onboarding or popups load.
    return '''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Claude for Skyrim VR</title>
<style>
:root{color-scheme:dark;--orange:#ff985e;--line:#70452f}*{box-sizing:border-box}
body{margin:0;background:#18120e;color:#fff1e6;font:17px/1.5 system-ui,sans-serif}main{max-width:760px;margin:7vh auto;padding:24px}
h1{font-size:clamp(2rem,6vw,3.25rem);margin:.15em 0}h2{margin-top:0}p{color:#e2c7b6}section{background:#251911;border:1px solid var(--line);border-radius:16px;padding:22px;margin:16px 0}
small,a,.eyebrow{color:var(--orange)}button{background:var(--orange);color:#23140d;border:0;border-radius:8px;padding:.65em 1em;font:inherit;font-weight:700;cursor:pointer}button:disabled{opacity:.55}details{padding:12px 0}summary{cursor:pointer;color:var(--orange)}code{white-space:nowrap}a{margin-right:12px}select{font:inherit;margin-right:8px}
</style><main><div class="eyebrow">SKYRIMNET EFFICIENT · VR EDITION</div><h1>Claude for Skyrim VR</h1>
<p>One connection for SkyrimNet dialogue, screenshots, and decisions.</p>
<section><h2>Claude connection</h2><p id="status" role="status">Checking…</p>
<div id="signin" hidden><p>Sign in to your authorized Claude account with Claude Code. If needed, <a href="https://code.claude.com/docs/en/setup" target="_blank" rel="noopener">install Claude Code</a> first.</p><p>In a terminal, run <code>claude auth login</code>, then return here.</p><button type="button" id="connect">Check Claude connection</button></div>
<p id="link" role="status"></p></section>
<section><h2>Economy routing</h2><p><strong>Haiku</strong> handles short checks, decisions, translation and standard screenshots. <strong>Sonnet</strong> handles dialogue, memories, character writing and detailed screenshots. Never Opus or Fable in this mode. If one tier is absent from your model list, the other is used.</p>
<p id="models"></p><label for="vision">Screenshot test:</label> <select id="vision"><option value="vision">Standard</option><option value="vision_quality">Detailed</option></select><button id="test" disabled>Test</button><p id="result" role="status"></p></section>
<section><h2>Activity</h2><p id="usage">Loading local token counts…</p><small>Recorded tokens are not your remaining Claude plan allowance.</small></section>
<details><summary>Advanced</summary><p>Optional: restore the original MultiProxy dashboard, theme, and provider controls.</p><button id="efficientProviderMode" onclick="efficientChangeProviders(true)">Enable other providers</button><span id="efficientProviderError" role="status"></span></details>
</main><script>''' + SCRIPT + '''
const el = id => document.getElementById(id);
async function api(path, body){
 const r=await fetch(path, body===undefined?{}:{method:'POST',headers:{'Content-Type':'application/json','X-MultiProxy':'1'},body:JSON.stringify(body)});
 const d=await r.json(); if(!r.ok)throw Error(d.detail||d.error?.message||'Request failed');return d;
}
async function status(){
 try{const s=await api('/config/claude-vr/status');el('status').textContent=s.ready?'Connected · Claude is ready':s.installed?'Sign in to Claude to continue.':'Claude Code was not found.';
 el('signin').hidden=s.ready;el('test').disabled=!s.ready||el('vision').disabled;
 el('link').textContent=s.linked?'SkyrimNet folder detected automatically.':'SkyrimNet not linked yet. Run Start Claude for Skyrim VR.cmd from the enabled MO2 mod.';
 el('models').textContent='Standard: '+s.standard+' · Detailed: '+s.detailed;
 el('usage').textContent=s.usage===null?'No recorded Claude requests yet.':s.usage;
 }catch(e){el('status').textContent='Could not read Claude status. Retry in a moment.';}
}
el('connect').onclick=async()=>{el('connect').disabled=true;el('status').textContent='Checking the Claude connection…';try{await api('/config/claude-vr/connect',{});await status();}catch(e){await status();el('status').textContent=e.message;}finally{el('connect').disabled=false;}};
el('test').onclick=async()=>{el('test').disabled=true;el('vision').disabled=true;el('result').textContent='Sending one test image to Claude…';try{const r=await api('/config/routing/test',{job:el('vision').value});el('result').textContent=r.line;}catch(e){el('result').textContent=e.message;}finally{el('vision').disabled=false;await status();}};
status();setInterval(()=>{if(!el('connect').disabled)status();},12000);
</script></html>'''
