import unittest
import numpy as np
from research.prepare import features_from_history
from research.metrics import select_threshold
from research_v3.train import forecast, sample_weights
from research_v3.events import episode_metrics, STEP_NS


class FixedModel:
    def predict(self,X):return np.full(len(X),-3.)


class ModelContractTests(unittest.TestCase):
    def test_linear_uses_horizon_rate10(self):
        X=features_from_history([[10,9,8,7,6,5]])
        self.assertAlmostEqual(forecast(None,{'id':'linear10'},X,15)[0],13)
        self.assertAlmostEqual(forecast(None,{'id':'linear10'},X,30)[0],16)

    def test_delta_once_and_nonnegative(self):
        X=features_from_history([[10]*6,[0]*6])
        np.testing.assert_equal(forecast(FixedModel(),{'id':'custom','target':'delta'},X,15),[7,0])
        np.testing.assert_equal(forecast(FixedModel(),{'id':'custom','target':'depth'},X,30),[0,0])
        with self.assertRaises(ValueError):forecast(None,{'id':'persistence'},X,10)

    def test_balancing_train_only(self):
        weights,factor=sample_weights([0,0,0,10])
        self.assertEqual(factor,3)
        np.testing.assert_equal(weights,[1,1,1,3])

    def test_hybrid_threshold_accounts_for_regression_false_positives(self):
        best,_=select_threshold([0,0,1,1],[.8,.1,.7,.2],[.3,.9],[1,0,0,1])
        self.assertEqual(best['threshold'],.3)
        self.assertEqual(best['tp'],2)
        self.assertEqual(best['fp'],1)

    def test_horizon_specific_event_lead_and_false_episodes(self):
        times=np.arange(5)*STEP_NS
        for horizon in (15,30):
            summary,_=episode_metrics(times,[0,1,1,0,0],[1,1,0,1,1],['a']*5,horizon)
            self.assertEqual(summary['median_lead_minutes_among_detected_known_onset'],horizon)
            self.assertEqual(summary['false_alarm_episodes'],2)
            self.assertEqual(summary['episodes_known_onset'],1)

    def test_event_gap_and_dry_alarm_no_credit(self):
        summary,records=episode_metrics(np.array([0,1,3,4])*STEP_NS,[0,1,1,0],[1,0,0,0],['a']*4,15)
        self.assertEqual(summary['episodes_all'],2)
        self.assertEqual(summary['episodes_censored_onset'],1)
        self.assertEqual(summary['detected_known_onset'],0)


if __name__=='__main__':unittest.main()
