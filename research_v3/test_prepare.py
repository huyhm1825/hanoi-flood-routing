import unittest
import numpy as np
import pandas as pd
from research.prepare import aggregate_observations
from research_v3.common import HERE, read
from research_v3.prepare import windows_for_deployment, assign_splits


class HorizonTests(unittest.TestCase):
    def setUp(self):
        self.config = read(HERE / 'protocol.json')
        self.times = pd.date_range('2022-01-01T00:00Z', periods=24, freq='5min')
        self.bins = pd.DataFrame({'deployment_id': 'a', 'bin_end': self.times,
                                  'depth_cm': np.arange(24.), 'reference_cm': 100 + np.arange(24.)})

    def test_real_horizons_and_causal_features(self):
        data, _ = windows_for_deployment(self.bins, self.config)
        np.testing.assert_equal(data['X'][0, :6], [5,4,3,2,1,0])
        np.testing.assert_equal(data['y'][0], [108,111])
        mutated = self.bins.copy()
        mutated.loc[mutated.index > 5, 'depth_cm'] = 999
        other, _ = windows_for_deployment(mutated, self.config)
        np.testing.assert_equal(data['X'][0], other['X'][0])

    def test_missing_lag_is_not_row_shifted(self):
        data, _ = windows_for_deployment(self.bins.drop(index=2), self.config)
        self.assertNotIn(self.times[5].value, data['decision_ns'])

    def test_missing_10m_label_does_not_exclude_15_30(self):
        self.bins.loc[7, 'reference_cm'] = np.nan
        data, _ = windows_for_deployment(self.bins, self.config)
        self.assertIn(self.times[5].value, data['decision_ns'])

    def test_paired_target_missing_and_zero(self):
        self.bins.loc[8, 'reference_cm'] = 0
        data, _ = windows_for_deployment(self.bins, self.config)
        self.assertEqual(data['y'][0,0], 0)
        self.bins.loc[11, 'reference_cm'] = np.nan
        data, report = windows_for_deployment(self.bins, self.config)
        self.assertNotIn(self.times[5].value, data['decision_ns'])
        self.assertGreater(report['coverage']['train']['individually_eligible']['15'], report['retained_windows'])

    def test_future_30m_embargo_and_history(self):
        t = pd.to_datetime(['2022-12-30T23:25Z','2022-12-30T23:30Z','2023-01-02T00:25Z','2023-01-02T00:30Z','2023-10-31T23:30Z'])
        np.testing.assert_equal(assign_splits(t,'a',self.config), [0,-1,-1,1,-1])
        np.testing.assert_equal(assign_splits(pd.to_datetime(['2023-07-02T01:00Z']), 'daily_new_falcon', self.config), [3])

    def test_duplicate_and_multi_station_fail(self):
        with self.assertRaises(ValueError):
            windows_for_deployment(pd.concat([self.bins,self.bins.iloc[:1]]), self.config)
        self.bins.loc[0,'deployment_id'] = 'b'
        with self.assertRaises(ValueError):
            windows_for_deployment(self.bins,self.config)

    def test_target_last_right_closed_bin_not_maximum(self):
        raw = pd.DataFrame({'deployment_id':['a']*4,'time':['2022-01-01T00:10:00Z','2022-01-01T00:10:01Z','2022-01-01T00:15:00Z','2022-01-01T00:15:01Z'],
                            'depth_raw_mm':[10,20,30,40],'depth_proc_mm':[100,900,0,700]})
        bins,_ = aggregate_observations(raw)
        self.assertEqual(bins.loc[bins['bin_end']==pd.Timestamp('2022-01-01T00:15Z'),'reference_cm'].item(), 0)


if __name__ == '__main__':
    unittest.main()
