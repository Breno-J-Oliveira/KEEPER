"""Teste funcional rápido do KEEPER: banco, autenticação, QR, CRUD e fluxo de presença."""
from pathlib import Path

import db
import security as sec

TEST_USERNAME = "smoketest"
TEST_EMAIL = "smoke@keeper.com"


def _limpar_usuario_teste() -> None:
    """Remove por completo o usuário de teste e seus vínculos (idempotente)."""
    with db.conn() as c:
        ids = [r[0] for r in c.execute("SELECT id_usuario FROM Usuarios WHERE username=?", (TEST_USERNAME,)).fetchall()]
        for uid in ids:
            c.execute("DELETE FROM Notificacoes WHERE id_usuario=?", (uid,))
            c.execute("DELETE FROM Solicitacoes_Gate WHERE id_usuario=?", (uid,))
            c.execute("DELETE FROM Registros_Acesso WHERE id_usuario=?", (uid,))
            c.execute("DELETE FROM Veiculos WHERE id_usuario=?", (uid,))
            c.execute("DELETE FROM Auditoria WHERE id_usuario=?", (uid,))
            c.execute("DELETE FROM Usuarios WHERE id_usuario=?", (uid,))


print("[1] Banco:", db.DB)
print("[2] Resumo inicial:", db.dashboard_resumo())

u, err = db.autenticar("breno", "Breno@123")
assert not err and u and u["tipo_acesso"] == "FUNCIONARIO", err
print("[3] Login funcionário: OK ->", u["nome_completo"])

admin, err = db.autenticar("admin", "Admin@123")
assert not err and admin and admin["tipo_acesso"] == "ADM", err
print("[4] Login ADM: OK")

token = sec.gerar_token(u["id_usuario"])
uid = sec.validar_token(token)
assert uid == u["id_usuario"]
print("[5] QR assinado/expiração: OK")

cars = db.listar_veiculos(u["id_usuario"])
assert cars, "Breno precisa de um veículo demo."
print("[6] FK usuário -> veículo: OK ->", cars[0]["placa"])

# CRUD temporário (limpeza total antes e depois: o teste é repetível).
_limpar_usuario_teste()
test_user = db.criar_usuario("Smoke Test", TEST_USERNAME, TEST_EMAIL, "Smoke@123", "FUNCIONARIO")
test_vehicle = db.criar_veiculo(test_user, "ZZZ9Z99", "Smoke Car", "Cinza")
assert db.usuario_por_id(test_user)
assert db.veiculo_por_id(test_vehicle)
print("[7] CREATE usuário + veículo: OK")

db.atualizar_usuario(test_user, "Smoke Test Atualizado", TEST_USERNAME, "smoke2@keeper.com", "FUNCIONARIO", "ATIVO")
db.atualizar_veiculo(test_vehicle, "ZZZ9Z99", "Smoke Car 2", "Preto", test_user)
print("[8] UPDATE usuário + veículo: OK")

assert db.registrar_entrada(test_user, test_vehicle, "SMOKE_TEST", "PORTARIA TESTE")
assert db.esta_dentro(test_user)
assert db.registrar_saida(test_user, test_vehicle, "SMOKE_TEST", "PORTARIA TESTE", "Saída de teste")
assert not db.esta_dentro(test_user)
print("[9] Entrada + saída: OK")

# Fluxo completo da máquina: solicitação → confirmação → finalização.
sid = db.criar_solicitacao(test_user, test_vehicle, "ZZZ9Z99", sec.gerar_token(test_user), 0.9, "ENTRADA", "PORTARIA TESTE")
assert db.responder_solicitacao(sid, True), "A confirmação deveria ser registrada."
assert db.finalizar_solicitacao(sid, test_user, test_vehicle, "ENTRADA", "PORTARIA TESTE"), "A finalização deveria registrar o acesso."
assert db.esta_dentro(test_user), "O funcionário deveria estar dentro após a finalização."
print("[10] Solicitação + confirmação + finalização (portão): OK")

# Saída pelo mesmo fluxo.
sid2 = db.criar_solicitacao(test_user, test_vehicle, "ZZZ9Z99", sec.gerar_token(test_user), 0.9, "SAIDA", "PORTARIA TESTE")
assert db.responder_solicitacao(sid2, True)
assert db.finalizar_solicitacao(sid2, test_user, test_vehicle, "SAIDA", "PORTARIA TESTE")
assert not db.esta_dentro(test_user)
print("[11] Fluxo de saída completo: OK")

# Duplicidades precisam de mensagens claras (nunca erro cru do SQLite).
try:
    db.criar_usuario("Outro", TEST_USERNAME, "outro@keeper.com", "Outro@123")
    raise SystemExit("ERRO: username duplicado foi aceito.")
except ValueError as ex:
    assert "UNIQUE" not in str(ex).upper(), ex
    print("[12] Duplicidade de usuário com mensagem clara: OK ->", ex)

print("[13] Auditoria disponível:", len(db.auditoria(20)))
print("[14] Modelos presentes:", [str(p) for p in [Path(sec.MODELS / n) for n in sec.MODEL_URLS] if p.exists()])
print("[15] OCR disponível:", sec.ocr_disponivel())

# --- [17] Pedestre: acesso sem veículo (placa dispensada; QR + rosto + confirmação continuam valendo) ---
_uid = int(u["id_usuario"])
_sid = db.criar_solicitacao(_uid, None, "PEDESTRE", sec.gerar_token(_uid), 0.9, "ENTRADA", "PORTARIA SMOKE")
assert db.solicitacao_por_id(_sid)["id_veiculo"] is None
assert db.responder_solicitacao(_sid, True) and db.finalizar_solicitacao(_sid, _uid, None, "ENTRADA", "PORTARIA SMOKE")
assert db.esta_dentro(_uid) and db.historico(_uid)[0]["placa"] == "PEDESTRE"
_sid = db.criar_solicitacao(_uid, None, "PEDESTRE", sec.gerar_token(_uid), 0.9, "SAIDA", "PORTARIA SMOKE")
assert db.responder_solicitacao(_sid, True) and db.finalizar_solicitacao(_sid, _uid, None, "SAIDA", "PORTARIA SMOKE") and not db.esta_dentro(_uid)
print("[17] Pedestre (entrada e saída sem veículo): OK")

# --- [18] OCR por texto livre: lê tudo e confere com as placas CADASTRADAS ---
_P = ["ABC1D23", "XYZ9K88"]
assert sec.achar_placa_cadastrada(["VISITA ABC1D23 PORTARIA"], _P) == "ABC1D23"      # placa no meio de outras palavras
assert sec.achar_placa_cadastrada(["A8C1D23"], _P) == "ABC1D23"                      # confusão típica do OCR (B/8)
assert sec.achar_placa_cadastrada(["ABC1D24"], _P) is None                           # 1 caractere errado NÃO é aceito por padrão
assert sec.achar_placa_cadastrada(["QWE4R56"], _P) is None                           # placa desconhecida
assert sec.achar_placa_cadastrada(["ABC1D23 XYZ9K88"], _P) is None                   # duas placas no texto: ambíguo
print("[18] OCR de texto livre (casamento com placas cadastradas): OK")

# --- [19] Migração: banco ANTIGO (veículo obrigatório) passa a aceitar pedestre sem perder dados ---
import os, sqlite3, tempfile
_antigo = os.path.join(tempfile.mkdtemp(), "antigo.db")
_c = sqlite3.connect(_antigo)
_c.executescript("""
CREATE TABLE Registros_Acesso (id_registro INTEGER PRIMARY KEY AUTOINCREMENT, id_usuario INTEGER NOT NULL, id_veiculo INTEGER NOT NULL, status_presenca VARCHAR(10));
CREATE TABLE Solicitacoes_Gate (id_solicitacao INTEGER PRIMARY KEY AUTOINCREMENT, id_usuario INTEGER NOT NULL, id_veiculo INTEGER NOT NULL, placa_detectada VARCHAR(8) NOT NULL);
CREATE TABLE Notificacoes (id_notificacao INTEGER PRIMARY KEY AUTOINCREMENT, id_solicitacao INTEGER,
    FOREIGN KEY (id_solicitacao) REFERENCES Solicitacoes_Gate(id_solicitacao) ON DELETE CASCADE);
INSERT INTO Registros_Acesso(id_usuario, id_veiculo, status_presenca) VALUES (1, 1, 'DENTRO');
INSERT INTO Solicitacoes_Gate(id_usuario, id_veiculo, placa_detectada) VALUES (1, 1, 'ABC1D23');
INSERT INTO Notificacoes(id_solicitacao) VALUES (1);
""")
_c.commit(); _c.close()
_db_original, db.DB = db.DB, _antigo
try:
    db._migrar_veiculo_opcional()
    db._migrar_veiculo_opcional()          # idempotente: rodar de novo não muda nada
finally:
    db.DB = _db_original
_c = sqlite3.connect(_antigo)
for _tabela in ("Registros_Acesso", "Solicitacoes_Gate"):
    assert [r[3] for r in _c.execute(f"PRAGMA table_info({_tabela})") if r[1] == "id_veiculo"][0] == 0    # notnull = 0
    assert _c.execute(f"SELECT COUNT(*) FROM {_tabela}").fetchone()[0] == 1                                # dado preservado
assert _c.execute("SELECT COUNT(*) FROM Notificacoes").fetchone()[0] == 1                                  # cascata não apagou nada
_c.execute("INSERT INTO Registros_Acesso(id_usuario, id_veiculo, status_presenca) VALUES (2, NULL, 'DENTRO')")  # agora aceita pedestre
_c.close()
print("[19] Migração de banco antigo (id_veiculo opcional, sem perda de dados): OK")
_limpar_usuario_teste()
print("[16] Limpeza do usuário de teste: OK")
print("Tudo certo. Para testar câmera/face: scripts\\RUN_DEMO.cmd")
