import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "applications" / "api"))
import importar_dataset as imp


class ImportarDatasetTest(unittest.TestCase):
    def test_chave_e_minuscula_e_sem_acento(self):
        self.assertEqual([imp.chave(n) for n in ("Afogados", "Água Fria", "Poço", "  Ibura de Cima ")],
                         ["afogados", "agua fria", "poco", "ibura de cima"])

    def test_sem_o_csv_orienta_e_nao_quebra_o_compose(self):
        with patch.object(imp, "inspect") as inspect, tempfile.TemporaryDirectory() as pasta:
            inspect.return_value.has_table.return_value = False
            saida = io.StringIO()
            with redirect_stdout(saida):
                existe = imp.importar_dataset(MagicMock(), Path(pasta) / "nao_existe.csv")
        self.assertFalse(existe)
        self.assertIn("nao encontrado", saida.getvalue())
        self.assertIn("docker compose run --rm dados-init", saida.getvalue())

    def test_tabela_ja_importada_nao_le_o_csv(self):
        with patch.object(imp, "inspect") as inspect:
            inspect.return_value.has_table.return_value = True
            with redirect_stdout(io.StringIO()):
                self.assertTrue(imp.importar_dataset(MagicMock(), Path("/nao/existe.csv")))

    def test_espera_o_banco_aceitar_conexao_e_desiste_depois_de_todas_as_tentativas(self):
        from sqlalchemy.exc import OperationalError
        falha = OperationalError("conexao", {}, Exception("recusada"))
        engine = MagicMock()
        engine.connect.side_effect = [falha, falha, MagicMock()]
        with patch.object(imp.time, "sleep") as dormir, redirect_stdout(io.StringIO()):
            imp.esperar_banco(engine, tentativas=5, espera_s=1)
        self.assertEqual((engine.connect.call_count, dormir.call_count), (3, 2))
        engine.connect.side_effect = falha
        with patch.object(imp.time, "sleep"), redirect_stdout(io.StringIO()), self.assertRaises(OperationalError):
            imp.esperar_banco(engine, tentativas=3, espera_s=0)

    def test_main_sem_csv_para_antes_de_cadastrar_bairros_e_sensores(self):
        with patch.dict("os.environ", {"PLUVIA_DB_URL": "postgresql://x"}), patch.object(imp, "create_engine"), patch.object(imp, "esperar_banco"), \
                patch.object(imp, "importar_dataset", return_value=False), patch.object(imp, "cadastrar_unidades") as unidades, \
                patch.object(imp, "vincular_sensores") as sensores:
            imp.main()
        unidades.assert_not_called()
        sensores.assert_not_called()


if __name__ == "__main__":
    unittest.main()
