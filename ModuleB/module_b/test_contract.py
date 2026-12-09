"""Independent Draft 2020-12 schema validation for representative exchanges."""
import copy, json, sys, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent / 'vendor'))
from jsonschema import Draft202012Validator, FormatChecker
from scheduler import schedule

ROOT=Path(__file__).parent
class ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data=json.loads((ROOT/'example.json').read_text(encoding='utf-8'))
        cls.ins=json.loads((ROOT/'input.schema.json').read_text(encoding='utf-8'))
        cls.outs=json.loads((ROOT/'output.schema.json').read_text(encoding='utf-8'))
        Draft202012Validator.check_schema(cls.ins); Draft202012Validator.check_schema(cls.outs)
        cls.iv=Draft202012Validator(cls.ins,format_checker=FormatChecker())
        cls.ov=Draft202012Validator(cls.outs,format_checker=FormatChecker())
    def test_example_and_outputs(self):
        self.iv.validate(self.data)
        t,c=self.data['task'],self.data['context']
        outputs=[schedule(t,c,max_results=3),schedule(t,c,max_checks=0),schedule({},c),schedule(None,c)]
        t=copy.deepcopy(t); t['equipment']=['unobtainium']
        outputs.append(schedule(t,c))
        for output in outputs:
            with self.subTest(status=output['status']): self.ov.validate(output)
    def test_invalid_structures_rejected(self):
        for mutate in (lambda d:d['task'].pop('participants'),lambda d:d['context']['identity'].update(verified='true'),lambda d:d['task'].update(start='tomorrow')):
            d=copy.deepcopy(self.data); mutate(d)
            self.assertFalse(self.iv.is_valid(d))
    def test_schema_rejects_inconsistent_output(self):
        out=schedule(self.data['task'],self.data['context'])
        out['status']='infeasible_proven'; out['search_complete']=True
        self.assertFalse(self.ov.is_valid(out))

if __name__=='__main__': unittest.main()
