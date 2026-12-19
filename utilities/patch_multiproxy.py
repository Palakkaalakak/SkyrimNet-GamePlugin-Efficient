"""Apply the Efficient provider policy to the pinned MultiProxy program, at build time."""


def patch(source):
    def replace(old, new):
        nonlocal source
        if source.count(old) != 1:
            raise ValueError(f'MultiProxy source no longer matches patch anchor: {old[:100]}')
        source = source.replace(old, new)

    def before(anchor, text):
        replace(anchor, text + anchor)

    before('MAIN_PORT = _port_from_env("MULTIPROXY_PORT", _saved_main_port())', """def _efficient_port():
    try:
        with open(os.path.join(os.path.dirname(__file__), 'efficient-port.txt'), encoding='ascii') as file:
            port = int(file.read())
            return port if 1 <= port <= 65535 else _saved_main_port()
    except (OSError, ValueError):
        return _saved_main_port()


""")
    replace('MAIN_PORT = _port_from_env("MULTIPROXY_PORT", _saved_main_port())',
            'MAIN_PORT = _port_from_env("MULTIPROXY_PORT", _efficient_port())')
    before('_KEY_CHANGED: dict', '''import efficient_proxy_mode as efficient_mode


def _efficient_full():
    return efficient_mode.enabled(_load_config())


def _efficient_claude(ai):
    return efficient_mode.claude_model(ai, _service_id)


def _efficient_default(task="dialogue"):
    return efficient_mode.economy_model(task, _claude_models_last_good or CLAUDE_STATIC_FALLBACK_MODELS)


''')
    before('    if route is None and name and not routing.is_reserved(req.model)', '''    if not _efficient_full() and found is not None and (name or routing.is_reserved(req.model)):
        route, job = {"ais": [_efficient_default(found.key)], "how": "order"}, found.key
''')
    before('    if not cands:\n        return await _answer_by_model(req, request, request_id)', '''    if not _efficient_full():
        cands = [routing.Candidate(_efficient_default(plan.recognition.key), "Claude economy", pos=0)]
''')
    before('    if is_unclaimed_slash_model(model):\n        # A real HTTP error', '''    if not _efficient_full():
        allowed = efficient_mode.models(models, _service_id)
        if not allowed and req.model:
            raise HTTPException(status_code=403, detail=efficient_mode.BLOCKED)
        rec = request_facts.current()
        job = (rec.job_key or "dialogue") if rec is not None else "dialogue"
        model = _efficient_default(job)
''')
    before('    await decision_providers.refresh(wait=False)             # Ollama / Nano-GPT decision models:', '''    if not _efficient_full():
        stand_in = await call_jev_stand_in(model, req.state, questions, request_id, via=via, claude_only=True)
        if stand_in is None:
            raise HTTPException(status_code=503, detail="Connect Claude on the Skyrim VR dashboard before using decisions.")
        status, body, real_model, provider = stand_in
        if rec is not None:
            rec.status = status
        if status == 200:
            _record_answer(provider, _answer_confidence(questions, body))
        await _record_speed(real_model, time.time() - start, status == 200, provider=provider, extra_roles=["Decisions"])
        return JSONResponse(content=body, status_code=status, headers=request_facts.response_headers(rec))
''')
    replace('via: str = "", skip: tuple = ()) -> Optional[tuple[int, dict, str, str]]:',
            'via: str = "", skip: tuple = (), *, claude_only: bool = False) -> Optional[tuple[int, dict, str, str]]:')
    before('        if display_name in skip or not is_ready():', '''        if (claude_only or not _efficient_full()) and display_name != "Claude":
            continue
        if display_name == "Claude" and (claude_only or not _efficient_full()):
            real_model = _efficient_default("decisions")
''')
    before('    st = decision_handles.active().status()\n    local_off', '''    if not _efficient_full():
        return [{"id": "setup", "label": "Claude", "reason": "", "short": "", "paid": False}]
''')
    before('    prov = decision_providers.by_choice(who)', '''    if not _efficient_full() and who != "setup":
        raise HTTPException(status_code=403, detail=efficient_mode.BLOCKED)
''')
    before('    if _decision_test_choices()[0]["reason"]:', '''    if not _efficient_full():
        raise HTTPException(status_code=403, detail=efficient_mode.BLOCKED)
''')
    before('    names = ["claude"]\n', '''    if not _efficient_full():
        rows = (await _claude_status())["models"]
        return {"object": "list", "data": [{"id": row[0], "object": "model", "owned_by": "anthropic"}
                                             for row in rows if _efficient_claude(row[0]) and row[0].startswith(("claude-haiku-", "claude-sonnet-"))]}
''')
    # Build the original Claude card without making status calls to other providers.
    start = source.index('        {\n            "id": "claude", "name": "Claude (Anthropic)"')
    end = source.index('        _key_provider(', start)
    card = source[start:end].rstrip().removesuffix(',')
    replace(source[start:end], '        claude_card,\n')
    before('    ollama_status = await _ollama_status()\n    lmstudio_status', '''    claude_models_status = await _claude_status()
    claude_help = f"Connect Claude once. The default model is {_claude_model_label(_efficient_default())}."
    claude_card = ''' + card.lstrip() + '''
    if not _efficient_full():
        return _with_picker_info([claude_card])

''')
    replace('    claude_models_status = await _claude_status()\n    # What a request', '    # What a request')
    replace('    claude_help = f"No key needed. A job with no model named uses {_claude_model_label(_default_claude_model())}. (More in Help)"\n', '')
    before('@app.get("/health")', '''@app.post("/config/efficient-provider-mode")
async def efficient_provider_mode(request: Request):
    body = await _json_body(request)
    if type(body.get("enabled")) is not bool:
        raise HTTPException(status_code=400, detail="Send enabled as true or false.")
    cfg = _load_config()
    if body["enabled"]:
        cfg[efficient_mode.KEY] = True
    else:
        cfg.pop(efficient_mode.KEY, None)
    _save_config(cfg)
    return {"enabled": _efficient_full()}


class _EfficientProviderPaths:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and efficient_mode.blocked_path(scope["path"]) and not _efficient_full():
            return await JSONResponse({"detail": efficient_mode.BLOCKED}, status_code=403)(scope, receive, send)
        return await self.app(scope, receive, send)


app.add_middleware(_EfficientProviderPaths)

''')
    before('        "proxy_path": os.path.abspath(__file__),', '        "efficient_provider_mode": "all" if _efficient_full() else "claude",\n')
    replace('    default_provider = _default_provider_id()\n', '''    efficient_full = _efficient_full()
    default_provider = _default_provider_id() if efficient_full else "claude"
    efficient_panel = efficient_mode.panel(efficient_full)
    efficient_css = "" if efficient_full else "#tabLocal,#tabVoice,#tabOther,#tabDecisions,#tabModels,#tabBenchmarks,#ownAdd,#pgToggle{display:none!important}"
''')
    before('<body>\n{steps_ui.GONE_BOX_HTML}', '<style>{efficient_css}</style>\n')
    before("{tab_desc_ui.html('setup')}  <div", '{efficient_panel}\n')
    before('const PROVIDERS = {providers_json};', '{efficient_mode.SCRIPT}\nconst EFFICIENT_FULL = {_script_json(efficient_full)};\n')
    replace("function showMainTab(which) {\n", "function showMainTab(which) {\n  if (!EFFICIENT_FULL && ['local','voice','other','decisions','models','benchmarks','start'].includes(which)) which = 'setup';\n")
    replace("showMainTab('overview');          // last:", "showMainTab(EFFICIENT_FULL ? 'overview' : 'setup');          // last:")
    before('        flow, first_at = [], {}\n        for i, a in enumerate(saved):', """        if not _efficient_full():
            saved = efficient_mode.models(saved, _service_id)
""")
    replace('    get_started_first_run = _get_started_first_run(_load_config())',
            '    get_started_first_run = efficient_full and _get_started_first_run(_load_config())')
    replace('    help_first_run = ready_count == 0 and', '    help_first_run = efficient_full and ready_count == 0 and')
    replace('async def settings_port(request: Request):\n    data =', '''async def settings_port(request: Request):
    if os.path.isfile(os.path.join(os.path.dirname(__file__), 'efficient-port.txt')):
        raise HTTPException(status_code=400, detail="Change the port with Start Claude for Skyrim VR.cmd --port while the proxy is stopped.")
    data =''')
    # The live routing test must also work when no routes have been saved yet.
    before('    if route is None:\n        return {"ok": False, "line": "No route set', '''    if not _efficient_full():
        key = str((body or {}).get("job") or "") if isinstance(body, dict) else ""
        if key not in routing.IMAGE_JOBS and key != "dialogue" and not route:
            return {"ok": False, "line": "No route set · Set a route for this job first.", "seconds": 0}
        route = {"ais": efficient_mode.models((route or {}).get("ais", []), _service_id) or [_efficient_default(key)], "how": "order"}
''')
    before('    found = routing.Recognition((job_key,), routing.HOW_NAME, True)\n', '''    if route is None and not _efficient_full():
        route = {"ais": [_efficient_default(job_key)], "how": "order"}
''')
    before('    ok, theme_css = await read_limit.within("theme",', '''    if not _efficient_full():
        return HTMLResponse(efficient_mode.vr_dashboard())
''')
    before('@app.get("/health")', '''@app.get("/config/claude-vr/status")
async def efficient_vr_status():
    usage = None
    if ENABLE_SPEED_TRACKING:
        data = await stats_tokens()
        rows = [row for row in data["services"] if row["id"].lower() == "claude"]
        if rows:
            row = rows[0]
            tokens = "Token counts unavailable" if row["total"] is None else f"{row['total']:,} recorded tokens"
            usage = f"Last 7 days: {row['requests']:,} recorded requests · {tokens}"
    return {"ready": auth.is_ready, "installed": CLAUDE_PATH is not None,
            "linked": bool(_resolve_skyrimnet_dir_cached(skyrim_install_path)), "usage": usage,
            "standard": _efficient_default("vision"), "detailed": _efficient_default("vision_quality")}


@app.post("/config/claude-vr/connect")
async def efficient_vr_connect():
    global CLAUDE_PATH
    poll_cache.forget_which("claude")
    CLAUDE_PATH = await asyncio.to_thread(poll_cache.cached_which, "claude")
    if not CLAUDE_PATH:
        raise HTTPException(status_code=503, detail="Install Claude Code, then sign in on this PC.")
    try:
        await auth.ensure_ready(force=not auth.is_ready, timeout=65)
        await _fetch_claude_models(force=True)
    except Exception:
        raise HTTPException(status_code=503, detail="Claude is not connected yet. Sign in with Claude Code and try again.")
    if not auth.is_ready:
        raise HTTPException(status_code=503, detail="Claude is not connected yet. Sign in with Claude Code and try again.")
    return {"ready": True}


async def _efficient_check_existing_login():
    if not _efficient_full() and CLAUDE_PATH and not auth.is_ready:
        try:
            await auth.ensure_ready(timeout=65)
            await _fetch_claude_models()
        except Exception:
            pass  # No existing session: the dashboard asks the player to sign in.


''')
    replace('if OPEN_BROWSER_ON_START:\n        # Not at once', 'if OPEN_BROWSER_ON_START and _efficient_full():\n        # Not at once')
    replace('local_start_task = asyncio.create_task(_start_what_was_started())',
            'local_start_task = asyncio.create_task(_start_what_was_started() if _efficient_full() else asyncio.sleep(0))')
    before('    claude_path_task = asyncio.create_task(_claude_path_loop())',
           '    efficient_login_task = asyncio.create_task(_efficient_check_existing_login())\n')
    before('        claude_path_task.cancel()', '        efficient_login_task.cancel()\n')
    replace('if _claude_in_use():\n        try:', 'if _efficient_full() and _claude_in_use():\n        try:')
    compile(source, 'multiproxy.py', 'exec')
    return source
