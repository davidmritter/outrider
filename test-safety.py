import runpy, unittest
validate=runpy.run_path('flash-usb.py')['validate']
class Checks(unittest.TestCase):
    def test_flash(self):
        good=dict(type='disk',tran='usb',ro=False,rm=True,serial='DEMO',size=4000000000,mountpoints=[None])
        validate(good,1500000000)
        for change in [dict(rm=False),dict(type='part'),dict(serial=''),dict(ro=True),dict(tran='nvme'),dict(size=100),dict(mountpoints=['/']),dict(children=[dict(type='part',mountpoints=['[SWAP]'])]),dict(children=[dict(type='part',mountpoints=[None],children=[{}])])]:
            with self.subTest(change=change), self.assertRaises(SystemExit):
                validate(good|change,1500000000)
if __name__=='__main__': unittest.main()
