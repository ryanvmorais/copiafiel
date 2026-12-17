"""
Testes da linha de comando (``python -m copiafiel``).

Os testes chamam ``main`` com a lista de argumentos e leem a saída pelo ``capsys``: nenhum processo
é criado, e nada toca rede nem disco.
"""

from __future__ import annotations

import pytest
from falsos import ExecutorFalso, Programa

from copiafiel import __version__, backup
from copiafiel.__main__ import main


def test_version_mostra_o_nome_e_a_versao(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as saida:
        main(["--version"])

    assert saida.value.code == 0
    assert capsys.readouterr().out == f"copiafiel {__version__}\n"


def test_sem_argumento_mostra_o_uso_e_falha(capsys: pytest.CaptureFixture[str]) -> None:
    # Num agendador, uma chamada incompleta tem de aparecer como falha, nunca como backup feito.
    assert main([]) == 2
    assert capsys.readouterr().err.startswith("usage: copiafiel")


@pytest.mark.parametrize(
    "argumentos", [["restaurar"], ["--senha", "x"], ["backup", "--senha", "x"]]
)
def test_subcomando_ou_opcao_desconhecida_mostra_o_uso_e_falha(
    argumentos: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    # O backup não aceita configuração por argumento: a senha não vai para a lista de processos.
    with pytest.raises(SystemExit) as saida:
        main(argumentos)

    assert saida.value.code == 2
    assert capsys.readouterr().err.startswith("usage: copiafiel")


# ---------------------------------------------------------------------------
# Subcomando backup
# ---------------------------------------------------------------------------


SENHA = "s3nh4-da-origem"

VARIAVEIS = {
    "DATABASE_URL": f"postgresql://app:{SENHA}@db.exemplo:5432/railway",
    "AGE_RECIPIENTS": "age1primeira",
    "S3_ENDPOINT": "https://conta.r2.cloudflarestorage.com",
    "S3_BUCKET": "backups",
    "S3_ACCESS_KEY_ID": "id-do-armazenamento",
    "S3_SECRET_ACCESS_KEY": "segredo-do-armazenamento",
}


@pytest.fixture
def ambiente(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    """
    Limpa as variáveis do backup que o ambiente de quem roda os testes possa ter.

    Args:
        monkeypatch (pytest.MonkeyPatch): desfaz as mudanças no fim do teste.

    Returns:
        pytest.MonkeyPatch: o mesmo, para o teste definir as variáveis.
    """
    for nome in [*VARIAVEIS, "S3_PREFIX", "S3_REGION"]:
        monkeypatch.delenv(nome, raising=False)
    return monkeypatch


def test_backup_sem_as_variaveis_nomeia_cada_uma_e_falha(
    ambiente: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    ambiente.setenv("S3_BUCKET", "backups")

    assert main(["backup"]) == 1
    capturado = capsys.readouterr()
    assert capturado.err == (
        "[configuração] faltam as variáveis de ambiente DATABASE_URL, AGE_RECIPIENTS, "
        "S3_ENDPOINT, S3_ACCESS_KEY_ID, S3_SECRET_ACCESS_KEY\n"
        "[resumo] o backup falhou na etapa configuração; nada foi enviado ao bucket\n"
    )
    # A versão sai antes de a configuração ser lida: a execução que falha nela também a mostra.
    assert capturado.out == f"[versão] copiafiel {__version__}\n"


def test_backup_com_a_url_malformada_falha_sem_mostrar_a_senha(
    ambiente: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for nome, valor in VARIAVEIS.items():
        ambiente.setenv(nome, valor)
    ambiente.setenv("DATABASE_URL", f"postgresql://app:{SENHA}@db.exemplo:porta/railway")

    assert main(["backup"]) == 1
    assert capsys.readouterr().err == (
        "[configuração] DATABASE_URL malformada: a porta não é um número\n"
        "[resumo] o backup falhou na etapa configuração; nada foi enviado ao bucket\n"
    )


def test_um_erro_inesperado_sai_pelo_log_mascarado_e_falha(
    ambiente: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # Sem a captura final, o Python escreveria o traceback na saída de erro, fora da máscara.
    for nome, valor in VARIAVEIS.items():
        ambiente.setenv(nome, valor)

    def falhar(*_argumentos: object) -> backup.Resultado:
        raise ValueError(f"valor inesperado perto de {SENHA}")

    ambiente.setattr(backup, "_etapas", falhar)

    assert main(["backup"]) == 1
    erro = capsys.readouterr().err
    assert erro == (
        "[resumo] o backup parou num erro inesperado (ValueError): valor inesperado perto de ***\n"
    )
    assert "Traceback" not in erro


def test_backup_com_a_configuracao_completa_passa_da_configuracao(
    ambiente: pytest.MonkeyPatch, executor_falso: ExecutorFalso
) -> None:
    # Controle dos dois testes acima: com tudo definido, a configuração não reclama e o backup
    # começa pela validação da chave. O ``age`` recusa, para o teste parar ali.
    for nome, valor in VARIAVEIS.items():
        ambiente.setenv(nome, valor)
    executor_falso.programar("age", Programa(codigo=1))

    assert main(["backup"]) == 1
    assert [p.argumentos for p in executor_falso.abertos] == [
        ("age", "--encrypt", "--recipient", "age1primeira")
    ]
