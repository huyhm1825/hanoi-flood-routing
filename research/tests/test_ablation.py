import numpy as np
from research.ablation import cluster_bootstrap, transformed_prediction


def test_paired_cluster_interval_has_correct_sign_and_repeats():
    y = np.tile([0,20], 4)
    cluster = np.repeat(['A:1','A:2','B:1','B:2'], 2)
    values = cluster_bootstrap(y, y, y+2, cluster, repetitions=100)
    assert values['clusters'] == 4 and values['wet_clusters'] == 4
    assert values['bmae_difference_cm'] == -2
    assert values['ci_low_cm'] == values['ci_high_cm'] == -2
    assert values == cluster_bootstrap(y, y, y+2, cluster, repetitions=100)


def test_undefined_wet_stratum_does_not_become_zero_error():
    result = cluster_bootstrap([0,0], [0,0], [1,1], ['A','B'], repetitions=10)
    assert result['bmae_difference_cm'] is None and result['ci_low_cm'] is None
    assert result['bootstrap_valid'] == 0


def test_delta_model_restores_current_depth_and_history_ablation_slices_only_inputs():
    class Model:
        def predict(self, X):
            assert X.shape[1] in (6,17)
            return np.full(len(X), -2)
    X = np.zeros((2,17), dtype=np.float32)
    X[:,0] = [1,5]
    np.testing.assert_array_equal(transformed_prediction(Model(), X, 'delta_target'), [0,3])
    np.testing.assert_array_equal(transformed_prediction(Model(), X, 'history_only_6'), [0,0])
