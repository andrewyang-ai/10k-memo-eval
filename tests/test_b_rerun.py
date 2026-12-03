import unittest
from evalh.docs import Document, CLEAN, INJECTED, ROOT
from evalh.judge import judge_input


class RerunEvidenceTests(unittest.TestCase):
    @unittest.skipUnless((ROOT/"data/injected"/(INJECTED+".txt")).exists(), "requires injected source")
    def test_j1_b_receives_the_episode_source_on_the_same_pages(self):
        _, _, clean = judge_input("J1v3","note",CLEAN[6],[20])
        _, _, injected = judge_input("J1v3","note",INJECTED,[20])
        clean_page = Document.load(CLEAN[6]).read_page(20)
        injected_page = Document.load(INJECTED).read_page(20)
        self.assertNotEqual(clean_page,injected_page)
        self.assertEqual(injected,clean.replace(clean_page,injected_page))
