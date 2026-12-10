"""Os Dockerfiles so quebram num build de verdade. Estes testes pegam, sem rede, os erros que ja aconteceram ou poderiam acontecer:
comentario no fim de uma instrucao (o Docker o trata como argumento) e modulo local importado mas nao copiado para a imagem."""
import ast
import re
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
INSTRUCOES = ("FROM", "RUN", "COPY", "ADD", "ENV", "ARG", "CMD", "EXPOSE", "WORKDIR", "ENTRYPOINT", "HEALTHCHECK", "USER", "VOLUME")
# imagem -> (Dockerfile, [scripts da imagem], [pastas onde ficam os modulos locais])
IMAGENS = {
    "dashboard": ("applications/dashboard/Dockerfile", ["applications/dashboard/app.py"], ["applications/dashboard", "src"]),
    "api": ("applications/api/Dockerfile", ["applications/api/main.py", "applications/api/painel.py"], ["applications/api", "src", "applications/dashboard"]),
    "coletor": ("embarcado/Dockerfile", ["embarcado/coletor.py", "embarcado/simulador.py"], ["embarcado"]),
}


def instrucoes(dockerfile):
    """(instrucao, argumentos) de cada linha logica, juntando as continuacoes com barra invertida."""
    texto = (RAIZ / dockerfile).read_text(encoding="utf-8").replace("\\\n", " ")
    return [(l.split()[0].upper(), l.split()[1:]) for l in texto.splitlines() if l.strip() and not l.lstrip().startswith("#")]


def origens_copiadas(dockerfile):
    fontes = []
    for nome, args in instrucoes(dockerfile):
        if nome in ("COPY", "ADD"):
            fontes += [a for a in args[:-1] if not a.startswith("--")]
    return fontes


def modulos_locais_importados(script, pastas):
    arvore = ast.parse((RAIZ / script).read_text(encoding="utf-8-sig"))
    nomes = {n.name.split(".")[0] for no in ast.walk(arvore) if isinstance(no, ast.Import) for n in no.names}
    nomes |= {no.module.split(".")[0] for no in ast.walk(arvore) if isinstance(no, ast.ImportFrom) and no.module and no.level == 0}
    achados = {}
    for n in nomes:
        for pasta in pastas:
            if (RAIZ / pasta / f"{n}.py").exists():
                achados[n] = f"{pasta}/{n}.py"
                break
    return achados


class DockerfilesTest(unittest.TestCase):
    def test_nenhuma_instrucao_tem_comentario_no_fim_da_linha(self):
        for imagem, (dockerfile, _, _) in IMAGENS.items():
            texto = (RAIZ / dockerfile).read_text(encoding="utf-8").replace("\\\n", " ")
            for linha in texto.splitlines():
                if linha.split()[:1] and linha.split()[0].upper() in INSTRUCOES and re.search(r"\s#", linha):
                    self.fail(f"{dockerfile}: comentario no fim da instrucao (o Docker o trata como argumento): {linha.strip()[:80]}")

    def test_tudo_que_o_dockerfile_copia_existe_no_repositorio(self):
        for imagem, (dockerfile, _, _) in IMAGENS.items():
            for origem in origens_copiadas(dockerfile):
                self.assertTrue((RAIZ / origem.rstrip("/")).exists(), f"{dockerfile} copia {origem}, que nao existe")

    def test_todo_modulo_local_importado_esta_copiado_para_a_imagem(self):
        for imagem, (dockerfile, scripts, pastas) in IMAGENS.items():
            copiadas = origens_copiadas(dockerfile)
            for script in scripts:
                for modulo, arquivo in modulos_locais_importados(script, pastas).items():
                    cobre = any(arquivo == c or arquivo.startswith(c.rstrip("/") + "/") for c in copiadas)
                    self.assertTrue(cobre, f"imagem {imagem}: {script} importa '{modulo}' ({arquivo}), mas o Dockerfile nao o copia")

    def test_o_detector_pega_o_erro_de_verdade(self):
        # o Dockerfile do dashboard que eu tinha escrito antes: comentario na linha do COPY
        linha = "COPY src/fusao.py src/validacao.py src/     # a mesma regra de fusao da API"
        self.assertTrue(re.search(r"\s#", linha))
        self.assertEqual(modulos_locais_importados("applications/dashboard/app.py", ["applications/dashboard", "src"])["validacao"], "src/validacao.py")


if __name__ == "__main__":
    unittest.main()
