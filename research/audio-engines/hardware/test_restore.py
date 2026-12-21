"""Exercise recovery without Docker, a sound card, the network or site data."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import session

class Recovery(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saved=Path(tmp.name)/"snapshot"
        self.state=dict(cid="fixture",track="sample",db=-50,loop=True,duration=120)
        self.saved.write_text(session.json.dumps(self.state))
        self.started=False
        self.music=False
        self.sent=[]
        self.pos=0
        self.calls=[]
        self.addCleanup(patch.stopall)
        patch.object(session,"saved",self.saved).start()
        patch.object(session,"audio_ok",return_value=True).start()
        patch.object(session,"command",side_effect=self.command).start()
        patch.object(session,"ready",side_effect=self.ready).start()
        patch.object(session,"player",side_effect=self.player).start()
        patch.object(session.sp,"run").start()
        patch.object(session.time,"sleep").start()

    def command(self,*args,**kw):
        self.calls.append(args)
        if args[1]=="ps":return "id"
        if args[1]=="inspect":return str(self.started).lower()
        self.assertEqual(args[1:],("start","fixture"))
        self.started=True

    def ready(self):
        self.assertTrue(self.started)
        self.pos+=.01
        return dict(self.state,file=4 if self.music else 0,pos=self.pos)

    def player(self,op,**kwargs):
        self.sent.append((op,kwargs))
        self.music=True

    def test_recovery(self):
        session.restore()
        self.assertFalse(self.saved.exists())
        self.assertEqual(self.sent,[("music",dict(channel=1,track="sample",db=-50,loop=True))])
        self.assertEqual(session.sp.run.call_count,2)
        self.assertEqual(session.sp.run.call_args_list[0].args[0][-1],session.probe)
        self.assertEqual(session.sp.run.call_args_list[1].args[0][-1],session.daemon)
        n=len(self.calls)
        session.restore()
        self.assertEqual(n,len(self.calls))

    def test_already_playing(self):
        self.started=self.music=True
        session.restore()
        self.assertFalse(self.sent)
        self.assertFalse(self.saved.exists())

    def test_retry_after_failure(self):
        session.command.side_effect=TimeoutError()
        with self.assertRaises(TimeoutError):session.restore()
        self.assertTrue(self.saved.exists())
        session.command.side_effect=self.command
        session.restore()
        self.assertTrue(self.music)

if __name__=="__main__":unittest.main()
