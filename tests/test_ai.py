import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
import base64
import copy
import io
import json
import threading
import time
import urllib.error

import pytest
from PySide6.QtCore import QTimer,Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from shapely.geometry import Point

from pavimenta import ai
from pavimenta.ai_render import render_views
from pavimenta.ai_ui import AIRunDialog,AIConfigDialog
from pavimenta.cad import load_drawing
from pavimenta.demo import create_demo
from pavimenta.geometry import analyze
from pavimenta.model import Settings
from pavimenta.project import face_key,save_project
from pavimenta.ui import MainWindow


@pytest.fixture(scope="session")
def qt_app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def example(tmp_path):
    source=tmp_path/"demo.dxf"
    create_demo(source)
    drawing=load_drawing(source,Settings())
    return source,drawing,analyze(drawing,Settings())


def response(rows,finish="STOP"):
    return {"candidates":[{"finishReason":finish,"content":{"parts":[{"text":json.dumps({"propuestas":rows})}]}}]}


def rows_for(ids,material="ACERA",confidence="alta"):
    return [{"id":i,"material":material,"confianza":confidence,"motivo":"Contexto de bordes revisado."} for i in ids]


def fake_provider(calls):
    def request(path,key,payload=None,timeout=60):
        calls.append((path,key,payload))
        prompt=payload["contents"][0]["parts"][0]["text"]
        ids=json.loads(prompt.split("IDs objetivo: ",1)[1].split("\n",1)[0])
        return response(rows_for(ids))
    return request


def state(analysis):
    return [(f.material,f.confirmed,f.reason,face_key(f)) for f in analysis.faces]


@pytest.mark.parametrize("bad",["missing","duplicate","unknown","bool_id","bad_material","bad_confidence","truncated"])
def test_invalid_or_incomplete_responses_are_rejected(bad):
    rows=rows_for([1,2])
    if bad=="missing": rows.pop()
    elif bad=="duplicate": rows.append(rows[0])
    elif bad=="unknown": rows[0]["id"]=300
    elif bad=="bool_id": rows[0]["id"]=True
    elif bad=="bad_material": rows[0]["material"]="ASFALTO INVENTADO"
    elif bad=="bad_confidence": rows[0]["confianza"]="100%"
    with pytest.raises(ai.AIError):
        ai.parse_response(response(rows,"MAX_TOKENS" if bad=="truncated" else "STOP"),{1,2})


def test_request_keeps_key_out_of_url_and_payload(monkeypatch):
    key="dummy-key-never-log-this"
    def open_request(request,timeout):
        assert key not in request.full_url
        assert key not in (request.data or b"").decode()
        assert request.get_header("X-goog-api-key")==key
        assert request.full_url.startswith("https://generativelanguage.googleapis.com/")
        return io.BytesIO(b'{"ok": true}')
    monkeypatch.setattr(ai.urllib.request,"urlopen",open_request)
    assert ai.request_json("/models",key)=={"ok":True}


@pytest.mark.parametrize("status",[400,401,403,404,429,503])
def test_api_errors_never_echo_provider_body_or_key(monkeypatch,status):
    key="dummy-secret-should-not-be-disclosed"
    def fail(request,timeout):
        body=json.dumps({"error":{"message":key,"details":[{"reason":"API_KEY_INVALID"}]}}).encode()
        raise urllib.error.HTTPError(request.full_url,status,key,{},io.BytesIO(body))
    monkeypatch.setattr(ai.urllib.request,"urlopen",fail)
    with pytest.raises(ai.AIError) as caught:
        ai.request_json("/models",key)
    assert key not in str(caught.value)


def test_model_list_uses_header_and_paginates(monkeypatch):
    calls=[]
    def request(path,key,payload=None,timeout=60):
        calls.append(path)
        if len(calls)==1:
            return {"models":[{"name":"models/gemini-4-hydrogen","supportedGenerationMethods":["generateContent"]}],"nextPageToken":"next token"}
        return {"models":[{"name":"models/embedding-only","supportedGenerationMethods":["embedContent"]}]}
    monkeypatch.setattr(ai,"request_json",request)
    assert ai.list_models("dummy")==["gemini-4-hydrogen"]
    assert "pageToken=next%20token" in calls[1]


def test_render_and_real_request_contract_are_staged(example,qt_app,monkeypatch):
    source,drawing,a=example
    calls=[]
    a.faces[0].material,a.faces[0].confirmed="EXCLUIR",True
    before=state(a)
    monkeypatch.setattr(ai,"request_json",fake_provider(calls))
    result=ai.classify(a,"dummy-key",notes="La calzada rodea la isleta.")
    assert state(a)==before
    assert result.requests==1
    assert a.faces[0].id not in result.face_keys
    payload=calls[0][2]
    assert payload["generationConfig"]["responseFormat"]["text"]["mimeType"]=="APPLICATION_JSON"
    parts=payload["contents"][0]["parts"]
    assert len(parts)==3
    for part in parts[1:]:
        assert part["inlineData"]["mimeType"]=="image/png"
        assert base64.b64decode(part["inlineData"]["data"]).startswith(b"\x89PNG\r\n\x1a\n")
    prompt=parts[0]["text"]
    assert str(source) not in prompt
    assert "dummy-key" not in prompt
    assert "440000" not in prompt and "4460000" not in prompt
    stats=ai.apply_result(a,result)
    assert stats["proposed"]==9
    assert a.faces[0].material=="EXCLUIR" and a.faces[0].confirmed
    assert all(not f.confirmed for f in a.faces[1:])


def test_failed_later_group_does_not_apply_partial_results(example,qt_app,monkeypatch):
    _,_,a=example
    before=state(a)
    calls=[]
    normal=fake_provider(calls)
    def request(*args,**kwargs):
        if calls:
            raise ai.AIError("Cuota agotada")
        return normal(*args,**kwargs)
    monkeypatch.setattr(ai,"BATCH_SIZE",3)
    monkeypatch.setattr(ai,"request_json",request)
    with pytest.raises(ai.AIError,match="Cuota"):
        ai.classify(a,"dummy")
    assert state(a)==before


def test_cancel_before_network_does_not_send_or_apply(example,qt_app,monkeypatch):
    _,_,a=example
    cancel=threading.Event()
    cancel.set()
    monkeypatch.setattr(ai,"request_json",lambda *args,**kwargs:pytest.fail("No network after cancel"))
    with pytest.raises(ai.AICancelled):
        ai.classify(a,"dummy",cancel=cancel)


def test_cancel_after_response_does_not_apply(example,qt_app,monkeypatch):
    _,_,a=example
    before=state(a)
    cancel=threading.Event()
    normal=fake_provider([])
    def request(*args,**kwargs):
        result=normal(*args,**kwargs)
        cancel.set()
        return result
    monkeypatch.setattr(ai,"request_json",request)
    with pytest.raises(ai.AICancelled):
        ai.classify(a,"dummy",cancel=cancel)
    assert state(a)==before


def test_apply_validates_geometry_and_entire_result_before_mutation(example):
    _,_,a=example
    keys={f.id:face_key(f) for f in a.faces}
    rows=[ai.Proposal(f.id,"ACERA","alta","contexto") for f in a.faces]
    result=ai.AIResult(rows,keys,ai.DEFAULT_MODEL,1)
    a.faces[-1].geometry=a.faces[-1].geometry.buffer(.1)
    before=state(a)
    with pytest.raises(ai.AIError,match="cambió"):
        ai.apply_result(a,result)
    assert state(a)==before
    result.face_keys={f.id:face_key(f) for f in a.faces}
    result.proposals[-1]=ai.Proposal(99999,"ACERA","alta","invalid ID")
    with pytest.raises(ai.AIError):
        ai.apply_result(a,result)
    assert state(a)==before


def test_low_confidence_remains_unassigned(example):
    _,_,a=example
    face=a.faces[0]
    result=ai.AIResult([ai.Proposal(face.id,"CALZADA","baja","No se distingue el borde")],{face.id:face_key(face)},ai.DEFAULT_MODEL,1)
    ai.apply_result(a,result)
    assert face.material=="SIN ASIGNAR" and not face.confirmed


def test_readiness_gate_and_no_network_on_dialog_open(example,qt_app,monkeypatch):
    _,_,a=example
    monkeypatch.setattr(ai,"request_json",lambda *args,**kwargs:pytest.fail("Unexpected automatic network call"))
    dialog=AIRunDialog(a,True,"")
    assert not dialog.run_button.isEnabled()
    dialog.accept()
    assert dialog.result()!=dialog.DialogCode.Accepted
    dialog.ready.setChecked(True)
    assert dialog.run_button.isEnabled()
    dialog.accept()
    assert dialog.result()==dialog.DialogCode.Accepted
    config=AIConfigDialog("",ai.DEFAULT_MODEL,False)
    assert config.key.echoMode()==config.key.EchoMode.Password
    config.reject()


def wait_worker(window,app):
    deadline=time.monotonic()+15
    while window.worker.isRunning() and time.monotonic()<deadline:
        app.processEvents()
        QTest.qWait(10)
    assert not window.worker.isRunning()
    app.processEvents()


def test_button_run_manual_correction_rerun_and_undo(example,qt_app,monkeypatch,tmp_path):
    source,drawing,a=example
    calls=[]
    monkeypatch.setattr(ai,"request_json",fake_provider(calls))
    window=MainWindow()
    window.source,window.drawing,window.analysis=source,drawing,a
    window.ai_key="dummy-session-key"
    window.show()
    window.refresh(fit=True)
    assert calls==[]

    def activate():
        dialog=qt_app.activeModalWidget()
        assert isinstance(dialog,AIRunDialog)
        assert not dialog.run_button.isEnabled()
        dialog.ready.setChecked(True)
        dialog.accept()

    QTimer.singleShot(0,activate)
    window.run_ai()
    wait_worker(window,qt_app)
    assert window.ai_runs==1 and len(calls)==1
    assert "Actuar de nuevo" in window.ai_run_btn.text()
    assert all(not face.confirmed for face in a.faces)
    face=a.faces[0]
    point=face.geometry.representative_point()
    window.mode.setCurrentIndex(window.mode.findData("MEDIANA"))
    window.canvas_click(point.x,point.y)
    assert face.confirmed and face.material=="MEDIANA"
    corrected=state(a)
    QTimer.singleShot(0,activate)
    window.run_ai()
    wait_worker(window,qt_app)
    assert window.ai_runs==2 and len(calls)==2
    assert face.confirmed and face.material=="MEDIANA"
    prompt=calls[1][2]["contents"][0]["parts"][0]["text"]
    ids=json.loads(prompt.split("IDs objetivo: ",1)[1].split("\n",1)[0])
    assert face.id not in ids
    window.undo()
    assert state(a)==corrected
    project=tmp_path/"safe.pavimenta.json"
    save_project(project,source,a,[])
    assert "dummy-session-key" not in project.read_text()
    window.dirty=False
    window.close()
    qt_app.processEvents()


@pytest.mark.skipif(os.name!="nt",reason="Windows user-bound DPAPI encryption")
def test_windows_key_encryption_roundtrip():
    from pavimenta.credentials import protect_key,unprotect_key
    key="dummy-PAVIMENTA-test-key-not-a-real-credential"
    encoded=protect_key(key)
    assert key not in encoded
    assert unprotect_key(encoded)==key


def test_backup_switches_on_503_and_reports_model(monkeypatch):
    calls=[]
    def request(path,*args,**kwargs):
        calls.append(path)
        if len(calls)==1:
            raise ai.APIError('ocupado',503)
        return {'ok':True}
    monkeypatch.setattr(ai,'request_json',request)
    result,model,count=ai.generate_with_backup({},'dummy',ai.DEFAULT_MODEL)
    assert result=={'ok':True} and model==ai.FALLBACK_MODELS[0] and count==2
    assert len(calls)==2


@pytest.mark.parametrize('status',[400,401,403,429])
def test_backup_does_not_retry_quota_or_credentials(monkeypatch,status):
    calls=[]
    def request(*args,**kwargs):
        calls.append(1)
        raise ai.APIError('error',status)
    monkeypatch.setattr(ai,'request_json',request)
    with pytest.raises(ai.APIError):
        ai.generate_with_backup({},'dummy',ai.DEFAULT_MODEL)
    assert len(calls)==1


def test_backup_is_bounded_and_can_be_disabled(monkeypatch):
    calls=[]
    def request(*args,**kwargs):
        calls.append(1)
        raise ai.APIError('ocupado',503)
    monkeypatch.setattr(ai,'request_json',request)
    with pytest.raises(ai.AIError,match='Ningún modelo'):
        ai.generate_with_backup({},'dummy',ai.DEFAULT_MODEL)
    assert len(calls)==3
    calls.clear()
    with pytest.raises(ai.AIError):
        ai.generate_with_backup({},'dummy',ai.DEFAULT_MODEL,enabled=False)
    assert len(calls)==1
