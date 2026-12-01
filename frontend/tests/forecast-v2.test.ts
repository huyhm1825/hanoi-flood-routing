import assert from 'node:assert/strict';
import test from 'node:test';
import { parseForecastBundle } from '../src/utils/forecast.ts';

function v2(): any {
  return { schema_version: 2, mode: 'historical_replay', model_id: 'xgb_l2_d3', source: 'fixture only',
    contract: { depth_unit: 'cm', history_bins: 6, bin_minutes: 5, target_interval_minutes: [5,10], threshold_cm: 10,
      cohort: 'validation', bundle_sha256: 'a'.repeat(64), dataset_sha256: 'b'.repeat(64), hybrid_threshold: .4 },
    validation: { windows: 10, balanced_mae_cm: 1, near_prediction_p90_error_cm: null },
    scenarios: [{ id: 'false_alarm', title: 'Error fixture', station: { id: 'nyc', name: 'NYC', latitude: 40.6, longitude: -74 },
      frames: [{ decision_at: '2023-04-23T00:00:00.000Z', current_depth_cm: 0, predicted_depth_cm: 2,
        baseline_depth_cm: 0, history_cm: [0,0,0,0,0,0], probability_10cm: .5, hybrid_alert: true, reference_depth_cm: 0 }] }] };
}

test('v2 preserves zero history and separates retrospective reference from prediction', () => {
  const result = parseForecastBundle(v2());
  assert.equal(result.contract?.target_interval_minutes[1], 10);
  assert.deepEqual(result.scenarios[0].frames[0].history_cm, [0,0,0,0,0,0]);
  assert.equal(result.scenarios[0].frames[0].hybrid_alert, true);
});
test('v2 rejects horizon/schema/hash changes and inconsistent hybrid outcomes', () => {
  for (const mutate of [(b: any) => b.contract.target_interval_minutes = [15,30],
    (b: any) => b.contract.bundle_sha256 = 'unverified', (b: any) => b.contract.depth_unit = 'mm',
    (b: any) => b.scenarios[0].frames[0].history_cm = [0],
    (b: any) => b.scenarios[0].frames[0].hybrid_alert = false]) {
    const data=v2(); mutate(data); assert.throws(() => parseForecastBundle(data));
  }
});
test('v2 missing scored windows cannot retain previous model results', () => {
  const data=v2(); const frame=data.scenarios[0].frames[0];
  Object.assign(frame, {current_depth_cm:null,predicted_depth_cm:null,baseline_depth_cm:null});
  assert.throws(() => parseForecastBundle(data));
  Object.assign(frame, {history_cm:null,probability_10cm:null,hybrid_alert:null,reference_depth_cm:null});
  assert.equal(parseForecastBundle(data).scenarios[0].frames[0].hybrid_alert,null);
});
