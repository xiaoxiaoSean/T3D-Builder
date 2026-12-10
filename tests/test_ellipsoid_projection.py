import pathlib
import sys
import unittest
from fractions import Fraction as Q
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'T3D-Builder/Kernel'))
import ellipsoid
import geometry
from sketch import BASE

class Projection(unittest.TestCase):
    def test_centered_and_translated_ellipsoid_conic(self):
        shape=ellipsoid.make({'radii':[3,2,1],'center':[4,5,6]}, {})
        curve=geometry.projection({'primitives':[shape]},BASE['XY'])[0]
        self.assertEqual(curve['center'],(4,5))
        self.assertEqual(curve['quadratic'],((Q(1,9),0),(0,Q(1,4))))
        self.assertEqual(curve['matrix'][2][2],Q(16,9)+Q(25,4)-1)
        self.assertEqual(curve['visibility'],'visible')
    def test_rotated_projection_uses_true_quadric(self):
        shape=ellipsoid.make({'radii':[3,2,1],'placement':{'origin':[0,0,0],'normal':['3/5',0,'4/5'],'xAxis':['4/5',0,'-3/5']}}, {})
        curve=ellipsoid.projection(shape,BASE['XY'])
        self.assertEqual(curve['quadratic'][0][0],Q(25,153))
        self.assertEqual(curve['quadratic'][1][1],Q(1,4))
        self.assertEqual(curve['quadratic'][0][1],0)

if __name__=='__main__':unittest.main()
