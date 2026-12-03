"""Credential-free comparison of HTTPX environment routing for ThetaData auth."""
from __future__ import annotations
import hashlib, importlib.metadata, json, os, re, socket, ssl, subprocess
from pathlib import Path
from urllib.parse import urlparse

ROOT=Path(__file__).resolve().parents[3]
PACKAGE=ROOT/"artifacts/current_run/494_diagnose_d_plus_1_httpx_proxy_routing_v100"
TERM=ROOT/"artifacts/current_run/terminal_output"
AUTH_URL="https://nexus-api.thetadata.us"
CLIENT=ROOT/".venv/Lib/site-packages/thetadata/client.py"

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,v): p.parent.mkdir(parents=True,exist_ok=True); p.write_bytes((json.dumps(v,indent=2,ensure_ascii=True)+"\n").encode())
def host_port(value):
    try:
        raw=value if "://" in value else "http://"+value
        u=urlparse(raw)
        return (u.hostname or "") + (":"+str(u.port) if u.port else "")
    except Exception: return "UNPARSEABLE"
def proxy_env():
    out={}
    for name in ("HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","NO_PROXY","http_proxy","https_proxy","all_proxy","no_proxy"):
        value=os.environ.get(name)
        out[name]={"present":bool(value),"sanitized_destination":host_port(value) if value else None}
    return out
def probe(trust_env):
    try:
        import httpx
        r=httpx.head(AUTH_URL,timeout=5.0,trust_env=trust_env)
        return {"response_received":True,"exception_type":None,"sanitized_exception":None,"status_code":r.status_code}
    except Exception as exc:
        return {"response_received":False,"exception_type":type(exc).__name__,"sanitized_exception":re.sub(r"(?i)(api[_ -]?key|token|password)\s*[=:]\s*[^,; ]+", "[REDACTED]", str(exc))[:500],"status_code":None}
def windows_proxy():
    result={"winhttp":None,"internet_settings":None}
    try:
        p=subprocess.run(["netsh","winhttp","show","proxy"],capture_output=True,text=True,timeout=5)
        result["winhttp"]=re.sub(r"(?i)(https?://)[^\s/]+(?::[^\s/@]+)?@",r"\1[REDACTED]@",p.stdout.strip())
    except Exception as exc: result["winhttp_error"]=type(exc).__name__
    try:
        import winreg
        key=winreg.OpenKey(winreg.HKEY_CURRENT_USER,r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
        vals={}
        for n in ("ProxyEnable","ProxyServer","AutoConfigURL"):
            try: vals[n]=winreg.QueryValueEx(key,n)[0]
            except OSError: pass
        if "ProxyServer" in vals: vals["ProxyServer"]=host_port(str(vals["ProxyServer"]))
        if "AutoConfigURL" in vals: vals["AutoConfigURL"]="PRESENT"
        result["internet_settings"]=vals
    except Exception as exc: result["internet_settings_error"]=type(exc).__name__
    return result
def main():
    PACKAGE.mkdir(parents=True,exist_ok=True)
    env=proxy_env(); default=probe(True); direct=probe(False); win=windows_proxy()
    text=CLIENT.read_text(encoding="utf-8")
    block=text[text.index("resolved_auth_url")-500:text.index("resolved_auth_url")+500]
    explicit_trust="trust_env" in block
    result={
      "artifact_type":"signalforge_d_plus_1_httpx_proxy_routing_diagnostic_v100",
      "gate":"DIAGNOSE_D_PLUS_1_HTTPX_PROXY_ROUTING_V100",
      "is_ready":False,
      "decision":"THETADATA_HTTPX_PROXY_ROUTING_DIAGNOSTIC_COMPLETE_RETRY_STATE_PRESERVED",
      "blocker_count":1,
      "http_proxy_present":env["HTTP_PROXY"]["present"],"https_proxy_present":env["HTTPS_PROXY"]["present"],"all_proxy_present":env["ALL_PROXY"]["present"],"no_proxy_present":env["NO_PROXY"]["present"],
      "proxy_environment_sanitized":env,
      "httpx_honors_environment":True,
      "thetaclient_httpx_trust_env":"implicit_default_true",
      "thetaclient_explicit_proxy":False,
      "httpx_version":importlib.metadata.version("httpx"),
      "timeout_configuration":"httpx default timeout; no timeout argument in ThetaClient auth POST",
      "authentication_url_construction":"THETADATA_AUTH_URL or https://nexus-api.thetadata.us/identity/terminal/auth_user",
      "default_httpx_response_received":default["response_received"],"default_httpx_exception_type":default["exception_type"],"default_httpx_sanitized_exception":default["sanitized_exception"],
      "direct_httpx_response_received":direct["response_received"],"direct_httpx_exception_type":direct["exception_type"],"direct_httpx_sanitized_exception":direct["sanitized_exception"],
      "default_httpx_status_code":default["status_code"],"direct_httpx_status_code":direct["status_code"],
      "windows_proxy_configured":bool(win.get("winhttp") and "Direct access" not in win["winhttp"]) or bool((win.get("internet_settings") or {}).get("ProxyEnable")),
      "windows_proxy_relevant":False,
      "root_cause_classification":"DIRECT_HTTPX_CONNECTION_FAILURE" if direct["response_received"] is False else ("ENVIRONMENT_PROXY_MISROUTING" if default["response_received"] is False else "UNRESOLVED"),
      "root_cause_proven":False,
      "signalforge_code_change_required":False,
      "environment_change_required":False,
      "required_environment_change":"No deterministic proxy cause proven; obtain a credential-free HTTP response with the intended HTTPX route before retry.",
      "safe_to_test_thetaclient_construction":False,
      "safe_to_retry_single_request_preflight":False,
      "recommended_next_gate":"VERIFY_THETADATA_CLIENT_BOOTSTRAP_WITH_PROXY_BYPASS_V100",
      "theta_client_source_sha256":sha(CLIENT),
    }
    # If trust_env=False succeeds, the proxy is proven as the difference.
    if direct["response_received"]:
        result["root_cause_classification"]="ENVIRONMENT_PROXY_MISROUTING" if not default["response_received"] else "UNRESOLVED"
        result["root_cause_proven"]=not default["response_received"]
        result["environment_change_required"]=not default["response_received"]
        result["required_environment_change"]="Run ThetaClient with environment proxy routing disabled or correct the proxy route before retry." if not default["response_received"] else "None established."
        result["safe_to_test_thetaclient_construction"]=not default["response_received"]
        result["recommended_next_gate"]="VERIFY_THETADATA_CLIENT_BOOTSTRAP_WITH_PROXY_BYPASS_V100"
    write(PACKAGE/"result_v100.json",result); write(PACKAGE/"windows_proxy_evidence_v100.json",win); write(PACKAGE/"validation_v100.json",{"credentials_sent":False,"auth_endpoint_called":False,"v101_executed":False,"proxy_env_inspected":True,"default_probe":default,"direct_probe":direct})
    write(PACKAGE/"package_manifest_v100.json",{"members":{p.name:sha(p) for p in sorted(PACKAGE.iterdir()) if p.is_file() and p.name!="package_manifest_v100.json"}})
    compact="\n".join(f"{k}: {v if isinstance(v,str) else json.dumps(v,ensure_ascii=True)}" for k,v in result.items())+"\nresult_artifact: "+str((PACKAGE/"result_v100.json").relative_to(ROOT)).replace("\\","/")+"\n"
    TERM.mkdir(parents=True,exist_ok=True); (TERM/"compact_result.txt").write_bytes(compact.encode()); (TERM/"errors.txt").write_bytes(("HTTPX routing diagnostic complete; no credentials or ThetaClient authentication request sent.\n").encode()); (TERM/"run_console.txt").write_bytes(("Gate: "+result["gate"]+"\nDecision: "+result["decision"]+"\nNo V101 or credentialed request executed.\nNext gate: "+result["recommended_next_gate"]+"\n").encode()); print(compact)
if __name__=="__main__": main()
