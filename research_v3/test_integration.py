import unittest
import numpy as np
from research_v3.integration import depth_levels,forecast_levels,encode_pair,score,STEP_NS


class IntegrationTests(unittest.TestCase):
    def test_red_preserved_forecast_amber_only(self):
        np.testing.assert_equal(depth_levels([0,9.9,10,19.9,20]),[0,0,1,1,2])
        np.testing.assert_equal(forecast_levels([0,20,10],[1,0,1]),[1,2,1])
        np.testing.assert_equal(encode_pair([0,1,2],[2,1,0]),[2,4,6])
        with self.assertRaises(ValueError):depth_levels([np.nan])

    def test_refusal_is_not_avoidance_and_only_affected_denominator(self):
        # Two routes plus refusal. Ground-truth state 6 affects baseline only.
        red=np.zeros((9,3),bool);red[6,0]=True
        exposed=red.astype(float)*100
        p={'selection':{'fastest':np.array([0,1,-1,0,0,0,1,1,-1])},'baseline':0,
           'red_intersects':red,'any_intersects':red,'duration':np.array([10,20,np.nan]),'baseline_eta':10,
           'fastest_hard_safe_eta':np.full(9,10.),'red_exposure':exposed,'amber_exposure':np.zeros((9,3)),'any_exposure':exposed}
        row,counts=score(np.arange(4)*STEP_NS,np.array([0,1,2,1]),np.array([6,6,6,0]),p,'fastest')
        self.assertEqual(row['decisions'],4)
        self.assertEqual(row['baseline_affected_red'],3)
        self.assertEqual(row['avoided_affected_red'],1)
        self.assertEqual(row['missed_affected_red'],1)
        self.assertEqual(row['refused_affected_red'],1)
        self.assertEqual(row['needless_detour_dry'],1)
        self.assertEqual(counts.sum(),4)


if __name__=='__main__':unittest.main()
