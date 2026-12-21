#!/usr/bin/env python3
"""Gera e lê o kustomization de um ambiente GitOps (gitops/envs/<ambiente>).

Uso:
  ambiente.py gerar <dev|hml|prd>                      só o namespace (ambiente vazio)
Cada ambiente vira o namespace cadastro-projetos-<ambiente> e usa o ingress compartilhado nginx-<ambiente>
(um IP por ambiente para todos os serviços da LUZA; ver ADR-004).
  ambiente.py gerar <dev|hml|prd> --acr NOME --tag SHA  namespace + cadastro-projetos na versão SHA
  ambiente.py tag <dev|hml|prd>                         imprime a tag publicada (vazio se nenhuma)

O arquivo é sempre regenerado inteiro, a partir dos parâmetros: o pipeline nunca edita YAML à mão.
"""

import argparse
import re
import sys
from pathlib import Path

AMBIENTES = ("dev", "hml", "prd")
RAIZ = Path(__file__).resolve().parent.parent / "gitops" / "envs"
APP = "cadastro-projetos"


def namespace(ambiente: str) -> str:
    return f"{APP}-{ambiente}"


def classe_ingress(ambiente: str) -> str:
    return f"nginx-{ambiente}"


def job_verificacao(tag: str) -> str:
    """Nome do Job de verificação da versão: um por tag, para o Flux criar um novo a cada promoção."""
    return f"{APP}-verificacao-{tag[:7]}"


_ACR = re.compile(r"^[a-z0-9]{5,50}$")
_TAG = re.compile(r"^[0-9a-f]{7,40}$")


def conteudo(ambiente: str, acr: str | None = None, tag: str | None = None) -> str:
    if ambiente not in AMBIENTES:
        raise ValueError(f"ambiente inválido: {ambiente}")
    if (acr is None) != (tag is None):
        raise ValueError("informe --acr e --tag juntos")
    linhas = [
        "# Gerado por scripts/ambiente.py — não edite à mão.",
        f"namespace: {namespace(ambiente)}",
        "resources:",
        "  - namespace.yaml",
    ]
    if acr is not None:
        if not _ACR.match(acr):
            raise ValueError(f"nome de ACR inválido: {acr}")
        if not _TAG.match(tag):
            raise ValueError(f"tag inválida (esperado SHA do git): {tag}")
        linhas += [
            f"  - ../../apps/{APP}/base",
            "images:",
            f"  - name: {APP}",
            f"    newName: {acr}.azurecr.io/{APP}",
            f"    newTag: {tag}",
            "patches:",
            f"  - target: {{kind: Ingress, name: {APP}}}",
            "    patch: |-",
            "      - op: replace",
            "        path: /spec/ingressClassName",
            f"        value: {classe_ingress(ambiente)}",
            f"  - target: {{kind: Job, name: {APP}-verificacao}}",
            "    patch: |-",
            "      - op: replace",
            "        path: /metadata/name",
            f"        value: {job_verificacao(tag)}",
            "      - op: replace",
            "        path: /spec/template/spec/containers/0/env/0/value",
            f'        value: "{tag[:7]}"',
        ]
    return "\n".join(linhas) + "\n"


def tag_publicada(ambiente: str, raiz: Path = RAIZ) -> str:
    arquivo = raiz / ambiente / "kustomization.yaml"
    m = re.search(r"^\s+newTag:\s*(\S+)\s*$", arquivo.read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else ""


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gerar")
    g.add_argument("ambiente", choices=AMBIENTES)
    g.add_argument("--acr")
    g.add_argument("--tag")
    t = sub.add_parser("tag")
    t.add_argument("ambiente", choices=AMBIENTES)
    a = p.parse_args(argv)
    if a.cmd == "tag":
        print(tag_publicada(a.ambiente))
        return 0
    try:
        texto = conteudo(a.ambiente, a.acr, a.tag)
    except ValueError as e:
        print(f"erro: {e}", file=sys.stderr)
        return 2
    (RAIZ / a.ambiente / "kustomization.yaml").write_text(texto, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
