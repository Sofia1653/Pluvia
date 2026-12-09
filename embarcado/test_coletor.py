import csv
import importlib.util
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
spec = importlib.util.spec_from_file_location('coletor', Path(__file__).resolve().parent / 'coletor.py')
coletor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(coletor)

class ColetorTest(unittest.TestCase):
    def test_reconexao_reassina_topicos_e_recusa_nao_assina(self):
        client = MagicMock()
        client.subscribe.return_value = (coletor.mqtt.MQTT_ERR_SUCCESS, 1)
        coletor.on_connect(client, None, None, 1, None)
        client.subscribe.assert_not_called()
        coletor.on_connect(client, None, None, 0, None)
        coletor.on_disconnect(client, None, None, 1, None)
        coletor.on_connect(client, None, None, 0, None)
        self.assertEqual(client.subscribe.call_count, 2)
        client.subscribe.assert_called_with([(coletor.TOPICO, 0), (coletor.TOPICO_CAMERA, 0)])

    def test_leituras_invalidas_nao_interrompem_gravacao(self):
        with patch.object(coletor.psycopg, 'connect') as conectar:
            for payload in [b'{}', b'[]', b'\xff', b'{"sensor_id":"x","distancia_cm":NaN}', b'{"sensor_id":"x","distancia_cm":true}', b'{"sensor_id":"x","distancia_cm":7.5}', b'{"sensor_id":"x","distancia_cm":8}']:
                coletor.on_message(None, None, SimpleNamespace(topic='pluvia/sensor01/leituras', payload=payload))
            executar = conectar.return_value.__enter__.return_value.execute
            self.assertEqual(executar.call_count, 2)
            self.assertEqual([c.args[1]['distancia'] for c in executar.call_args_list], [7.5, 8])
            self.assertTrue(all(c.args[1]['sensor'] == 'x' for c in executar.call_args_list))

    def test_camera_salva_binario_e_rejeita_payload_invalido(self):
        with tempfile.TemporaryDirectory() as pasta, patch.object(coletor, 'PASTA_IMAGENS', Path(pasta)), \
                patch.object(coletor.psycopg, 'connect'):
            # Fixture de transporte: testa preservacao dos bytes, nao decodificacao JPEG.
            imagem = b'\xff\xd8\x00\x80\xff\xd9'
            for topico, payload in [('pluvia/sensor01/camera', imagem), ('pluvia/sensor01/camera', b'{}'), ('pluvia/../camera', imagem)]:
                coletor.on_message(None, None, SimpleNamespace(topic=topico, payload=payload))
            arquivos = list(Path(pasta).rglob('*.jpg'))
            self.assertEqual(len(arquivos), 1)
            self.assertEqual(arquivos[0].read_bytes(), imagem)
            self.assertEqual(arquivos[0].parent.name, 'sensor01')

    def test_falha_no_banco_nao_interrompe_proximas_mensagens(self):
        with patch.object(coletor.psycopg, 'connect', side_effect=[coletor.psycopg.OperationalError('falha'), unittest.mock.MagicMock()]) as conectar:
            msg = SimpleNamespace(topic='pluvia/sensor01/leituras', payload=b'{"sensor_id":"x","distancia_cm":8}')
            coletor.on_message(None, None, msg)
            coletor.on_message(None, None, msg)
            self.assertEqual(conectar.call_count, 2)

    def test_falha_de_gravacao_descarta_leitura_e_proxima_consegue_gravar(self):
        with patch.object(coletor.psycopg, 'connect') as conectar:
            conn = conectar.return_value.__enter__.return_value
            conn.execute.side_effect = [coletor.psycopg.OperationalError('banco indisponivel'), None]
            msg = SimpleNamespace(topic='pluvia/sensor01/leituras', payload=b'{"sensor_id":"x","distancia_cm":8}')
            coletor.on_message(None, None, msg)
            coletor.on_message(None, None, msg)
            self.assertEqual(conn.execute.call_count, 2)

    def test_altura_vem_da_variavel_de_ambiente_e_so_vale_se_positiva(self):
        for valor, esperado in [('30', 30.0), ('0', None), ('-5', None), ('abc', None)]:
            with patch.dict(coletor.os.environ, {'PLUVIA_ALTURA_CM': valor}):
                self.assertEqual(coletor._altura_padrao_cm(), esperado)
        with patch.dict(coletor.os.environ, {}, clear=True):
            self.assertIsNone(coletor._altura_padrao_cm())

    def test_leitura_envia_altura_padrao_para_a_query(self):
        with patch.object(coletor.psycopg, 'connect') as conectar, patch.dict(coletor.os.environ, {'PLUVIA_ALTURA_CM': '30'}):
            coletor.on_message(None, None, SimpleNamespace(topic='pluvia/sensor01/leituras', payload=b'{"sensor_id":"PLUVIA_01","distancia_cm":12.5}'))
            sql, params = conectar.return_value.__enter__.return_value.execute.call_args.args
            self.assertIs(sql, coletor.SQL_LEITURA)
            self.assertEqual(params, {'sensor': 'PLUVIA_01', 'distancia': 12.5, 'altura': 30.0})

    def test_alerta_usa_a_altura_cadastrada_e_le_o_banco_no_maximo_a_cada_ttl(self):
        coletor._alturas.update(por_id={}, por_alias={}, lido_em=None)
        with patch.object(coletor.psycopg, 'connect') as conectar:
            conectar.return_value.__enter__.return_value.execute.return_value.fetchall.return_value = [
                ('sensor01', 'sensor01', 50.0), ('PLUVIA_01', None, 40.0)]
            self.assertEqual(coletor.altura_do_sensor('sensor01', agora=0), 50.0)
            self.assertEqual(coletor.altura_do_sensor('PLUVIA_01', agora=10), 40.0)
            self.assertIsNone(coletor.altura_do_sensor('demo', agora=20))
            self.assertEqual(conectar.call_count, 1)                                  # dentro do TTL: so a primeira leitura
            conectar.side_effect = coletor.psycopg.OperationalError('fora')
            self.assertEqual(coletor.altura_do_sensor('sensor01', agora=coletor.ALTURAS_TTL_S + 1), 50.0)   # banco fora: a ultima lida

    def test_alerta_ligado_recebe_a_altura_do_sensor(self):
        alerta = MagicMock(ativo=True)
        with patch.object(coletor, 'ALERTA', alerta), patch.object(coletor, 'altura_do_sensor', return_value=50.0), \
                patch.object(coletor.psycopg, 'connect'):
            coletor.on_message(None, None, SimpleNamespace(topic='pluvia/sensor01/leituras', payload=b'{"sensor_id":"sensor01","distancia_cm":20}'))
        alerta.processar.assert_called_once_with('sensor01', 20, 50.0)

    def test_foto_e_registrada_com_caminho_relativo_a_data(self):
        with tempfile.TemporaryDirectory() as raiz, patch.object(coletor.psycopg, 'connect') as conectar:
            imagens = Path(raiz) / 'imagens'
            with patch.object(coletor, 'PASTA_IMAGENS', imagens):
                coletor.on_message(None, None, SimpleNamespace(topic='pluvia/sensor01/camera', payload=b'\xff\xd8\x00\xff\xd9'))
            sql, params = conectar.return_value.__enter__.return_value.execute.call_args.args
            self.assertIs(sql, coletor.SQL_FOTO)
            self.assertEqual(params['sensor'], 'sensor01')
            self.assertEqual(params['bytes'], 5)
            self.assertRegex(params['caminho'], r'^imagens/sensor01/\d{8}_\d{6}_\d{6}\.jpg$')
            self.assertTrue((Path(raiz) / params['caminho']).exists())

    def test_falha_do_banco_ao_registrar_foto_mantem_o_arquivo(self):
        with tempfile.TemporaryDirectory() as raiz, \
                patch.object(coletor.psycopg, 'connect', side_effect=coletor.psycopg.OperationalError('fora')):
            with patch.object(coletor, 'PASTA_IMAGENS', Path(raiz) / 'imagens'):
                coletor.on_message(None, None, SimpleNamespace(topic='pluvia/sensor01/camera', payload=b'\xff\xd8\x00\xff\xd9'))
            self.assertEqual(len(list(Path(raiz).rglob('*.jpg'))), 1)


if __name__ == '__main__':
    unittest.main()
