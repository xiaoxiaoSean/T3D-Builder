import pathlib
import sys
import unittest
from fractions import Fraction as Q
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'T3D-Builder/Kernel'))
from sketch import number,parameters,ModelError

class Expressions(unittest.TestCase):
    def test_exact_functions_and_parameter_dependencies(self):
        values=parameters({'r':'sqrt(4/9)','h':'max(abs(-3),min(8,4))','v':'r*r*h'})
        self.assertEqual(values,{'r':Q(2,3),'h':Q(4),'v':Q(16,9)})
        self.assertEqual(number('sqrt(0)+sqrt(0.01)',{}),Q(1,10))
    def test_invalid_calls_and_nonreal_inputs(self):
        for expression in ['sqrt(-1)','sqrt(1,2)','abs()','min()','max(x=1)','__import__(1)','a.sqrt(4)']:
            with self.subTest(expression=expression),self.assertRaises(ModelError):number(expression,{})
        with self.assertRaises(ModelError) as error:number('sqrt(2)',{})
        self.assertEqual(error.exception.code,'UNSUPPORTED_EXACT_OPERATION')
    def test_cycle_and_budget_preserved(self):
        with self.assertRaises(ModelError):parameters({'a':'abs(b)','b':'sqrt(a)'})
        with self.assertRaises(ModelError):number('max(1000000001,1)',{})

if __name__=='__main__':unittest.main()
