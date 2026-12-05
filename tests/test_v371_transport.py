"""Docker HTTP wire tests, including tmpfs archive 404 and fragmented raw streams."""
import io,json,http.client,os,struct,sys,tarfile,tempfile,threading,unittest,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch
SOURCE=Path(__file__).resolve().parents[1]/'source';sys.path.insert(0,str(SOURCE))
from decision.code_manager import Docker,ExecCapture,demultiplex,stream_exec,export_output,extract

def frame(channel,data):return bytes([channel,0,0,0])+struct.pack('>I',len(data))+data

class Partial(io.BytesIO):
    def read(self,n=-1):return super().read(min(n,3) if n>=0 else 3)

class Framing(unittest.TestCase):
    def test_fragmented_header_and_binary_payload_are_exact(self):
        out=[];err=[];payload=bytes(range(256))*5
        demultiplex(Partial(frame(1,payload)+frame(2,b'actual error')),out.append,err.append,10000)
        self.assertEqual(b''.join(out),payload);self.assertEqual(b''.join(err),b'actual error')
    def test_truncated_frame_raises_instead_of_silent_success(self):
        with self.assertRaises(EOFError):demultiplex(io.BytesIO(frame(1,b'abc')[:-1]),lambda b:None,lambda b:None,100)
    def test_daemon_error_frame_keeps_actual_reason(self):
        errors=[]
        with self.assertRaisesRegex(RuntimeError,'permission denied'):demultiplex(io.BytesIO(frame(3,b'permission denied')),lambda b:None,errors.append,100)
        self.assertEqual(errors,[b'permission denied'])
    def test_output_budget_is_enforced(self):
        with self.assertRaises(ValueError):demultiplex(io.BytesIO(frame(1,b'12345')),lambda b:None,lambda b:None,3)

class Wire(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.calls=[];self.exit_code=0;self.stdout=b'Python completed\n';self.stderr=b''
        memory=io.BytesIO()
        with tarfile.open(fileobj=memory,mode='w') as stream:
            for name,data in [('output/plot.png',b'\x89PNG\r\n\x1a\nactual fixture'),('output/统计.tsv','check\tmean\nC0\t250\n'.encode())]:
                entry=tarfile.TarInfo(name);entry.size=len(data);stream.addfile(entry,io.BytesIO(data))
        self.tar=memory.getvalue();outer=self
        class Engine(BaseHTTPRequestHandler):
            protocol_version='HTTP/1.0'
            def do_GET(self):
                outer.calls.append(('GET',self.path,None))
                if self.path=='/version':value={'ApiVersion':'1.57'};status=200
                elif '/archive?' in self.path:value={'message':'Could not find the file /tmp/maizegs-stdout.txt'};status=404
                else:value={'Running':False,'ExitCode':outer.exit_code};status=200
                data=json.dumps(value).encode();self.send_response(status);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));outer.calls.append(('POST',self.path,body))
                if self.path.endswith('/exec'):
                    data=json.dumps({'Id':'export'}).encode();self.send_response(201);self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data);return
                self.send_response(200);self.send_header('Content-Type','application/vnd.docker.raw-stream');self.end_headers()
                payload=outer.tar if '/export/start' in self.path else outer.stdout
                wire=frame(1,payload)+frame(2,outer.stderr)
                for n in range(0,len(wire),13):self.wfile.write(wire[n:n+13]);self.wfile.flush()
            def log_message(self,*args):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Engine);threading.Thread(target=self.server.serve_forever,daemon=True).start()
        self.transport=patch('decision.code_manager.UnixHTTP',side_effect=lambda path:http.client.HTTPConnection('127.0.0.1',self.server.server_port,timeout=5));self.transport.start()
        self.docker=Docker()
    def tearDown(self):self.transport.stop();self.server.shutdown();self.server.server_close();self.temp.cleanup()
    def test_tmpfs_archive_404_reproduced_but_namespace_export_succeeds(self):
        with self.assertRaisesRegex(RuntimeError,'404'):self.docker.request('GET','/containers/c/archive?path=/tmp/maizegs-stdout.txt')
        self.calls.clear();archive=self.root/'result.tar'
        export_output(self.docker,'c',archive,1000,1000,lambda:None)
        self.assertEqual(archive.read_bytes(),self.tar)
        extract(archive,self.root/'output',(os.getuid(),os.getgid()))
        self.assertIn('250',(self.root/'output/统计.tsv').read_text())
        self.assertFalse(any('/archive?' in path for _,path,_ in self.calls))
        create=next(body for method,path,body in self.calls if path.endswith('/exec'))
        self.assertTrue(create['AttachStdout']);self.assertIn('tarfile',create['Cmd'][-1])
    def test_attached_stdout_stderr_saved_without_any_file_copy_api(self):
        self.stdout='开始执行\n'.encode();self.stderr=b'Traceback: original script failure\n';capture=ExecCapture()
        out=self.root/'stdout.txt';err=self.root/'stderr.txt'
        stream_exec(self.docker,'main',capture,stdout_path=out,stderr_path=err)
        self.assertIsNone(capture.error);self.assertTrue(capture.started.is_set());self.assertTrue(capture.finished.is_set())
        self.assertEqual(out.read_bytes(),self.stdout);self.assertEqual(err.read_bytes(),self.stderr)
        start=next(body for method,path,body in self.calls if path.endswith('/start'));self.assertFalse(start['Detach'])
    def test_stderr_is_not_interleaved_into_tar(self):
        self.stderr=b'export warning\n';destination=self.root/'out.tar'
        export_output(self.docker,'c',destination,1000,1000,lambda:None)
        self.assertEqual(destination.read_bytes(),self.tar)
    def test_nonzero_export_exit_retains_actual_stderr(self):
        self.exit_code=2;self.stderr=b'cannot read output file'
        with self.assertRaisesRegex(RuntimeError,'cannot read output file'):export_output(self.docker,'c',self.root/'out.tar',1000,1000,lambda:None)

if __name__=='__main__':unittest.main()
