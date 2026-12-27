/** Pandas-compatible EWMA used by the macro model. Version: macro-ewma-pandas-unbiased-v1 */

export const MODEL_VERSION = "macro-ewma-pandas-unbiased-v1";
export const Z_ABS_TOLERANCE = 1e-9;
export const RISK_OFF_THRESHOLD = 60;

export function ewmaMean(values: number[], span: number, minPeriods: number): number[] {
  const alpha = 2 / (span + 1);
  const out = new Array<number>(values.length).fill(Number.NaN);
  let prev = Number.NaN;
  let seen = 0;
  for (let i = 0; i < values.length; i += 1) {
    const x = values[i];
    if (!Number.isFinite(x)) {
      out[i] = prev;
      continue;
    }
    seen += 1;
    prev = Number.isFinite(prev) ? alpha * x + (1 - alpha) * prev : x;
    out[i] = seen >= minPeriods ? prev : Number.NaN;
  }
  return out;
}

export function ewmaStdUnbiased(values: number[], span: number, minPeriods: number): number[] {
  const com = (span - 1) / 2;
  const alpha = 1 / (1 + com);
  const oldWtFactor = 1 - alpha;
  const newWt = alpha;
  const out = new Array<number>(values.length).fill(Number.NaN);
  if (values.length === 0) return out;

  let mean = values[0];
  let cov = 0;
  let sumWt = 1;
  let sumWt2 = 1;
  let oldWt = 1;
  let nobs = Number.isFinite(mean) ? 1 : 0;
  if (!Number.isFinite(mean)) mean = Number.NaN;
  out[0] = nobs >= minPeriods ? Number.NaN : Number.NaN;

  for (let i = 1; i < values.length; i += 1) {
    const cur = values[i];
    const isObs = Number.isFinite(cur);
    if (isObs) nobs += 1;
    if (Number.isFinite(mean)) {
      sumWt *= oldWtFactor;
      sumWt2 *= oldWtFactor * oldWtFactor;
      oldWt *= oldWtFactor;
      if (isObs) {
        const oldMean = mean;
        if (mean !== cur) {
          mean = (oldWt * oldMean + newWt * cur) / (oldWt + newWt);
        }
        cov = (oldWt * (cov + (oldMean - mean) * (oldMean - mean)) + newWt * (cur - mean) * (cur - mean)) / (oldWt + newWt);
        sumWt += newWt;
        sumWt2 += newWt * newWt;
        oldWt += newWt;
        sumWt /= oldWt;
        sumWt2 /= oldWt * oldWt;
        oldWt = 1;
      }
    } else if (isObs) {
      mean = cur;
    }
    if (nobs >= minPeriods) {
      const numerator = sumWt * sumWt;
      const denominator = numerator - sumWt2;
      out[i] = denominator > 0 ? Math.sqrt(Math.max((numerator / denominator) * cov, 0)) : Number.NaN;
    }
  }
  return out;
}

export function ewmaZ(values: number[], smoothSpan: number, zSpan: number, zMinPeriods: number, zClip: number): number[] {
  const smooth = ewmaMean(values, smoothSpan, 5);
  const mu = ewmaMean(smooth, zSpan, zMinPeriods);
  const sd = ewmaStdUnbiased(smooth, zSpan, zMinPeriods);
  return smooth.map((value, index) => {
    if (!Number.isFinite(value) || !Number.isFinite(mu[index]) || !Number.isFinite(sd[index]) || sd[index] <= 1e-12) {
      return Number.NaN;
    }
    const z = (value - mu[index]) / sd[index];
    return Math.max(-zClip, Math.min(zClip, z));
  });
}

export function riskOffRaw(riskOffInflation: number, riskOffDisinflation: number): number {
  return riskOffInflation + riskOffDisinflation;
}

export function decisionRiskOff(riskOffFullPrecision: number, ok: boolean): boolean {
  return ok && riskOffFullPrecision >= RISK_OFF_THRESHOLD;
}
