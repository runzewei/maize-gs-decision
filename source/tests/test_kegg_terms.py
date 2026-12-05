"""The KEGG identifier and its adjacent name must be one tested term."""
import importlib.util
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from scripts.fetch_kegg_names import parse_list

SCRIPT = Path(__file__).resolve().parents[1]/'pipeline/scripts/08_prediction/09_annotate_genes.py'

class KeggTerms(unittest.TestCase):
    def test_identifier_name_pairs_do_not_double_count(self):
        spec = importlib.util.spec_from_file_location('maize_annotation_test', SCRIPT)
        module = importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules, {'numpy':types.ModuleType('numpy'),
                                      'pandas':types.ModuleType('pandas')}):
            spec.loader.exec_module(module)
        terms, names = module.kegg_entries(
            'K14488;ko04723;Retrograde endocannabinoid signaling;'
            'ko04710;Circadian rhythm')
        self.assertEqual(terms, {'K14488','ko04723','ko04710'})
        self.assertEqual(names['ko04723'], 'Retrograde endocannabinoid signaling')
        self.assertNotIn('Retrograde endocannabinoid signaling', terms)

    def test_official_list_pathway_aliases_match_ko_identifiers(self):
        names = parse_list('path:map04723\tRetrograde endocannabinoid signaling\nko:K14488\tKO example\n')
        self.assertEqual(names['ko04723'], 'Retrograde endocannabinoid signaling')
        self.assertEqual(names['K14488'], 'KO example')
