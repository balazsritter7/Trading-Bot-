"use client";

import type { SetupGrade, TrendLabel } from "@/lib/types";

export function gradeClass(grade: SetupGrade | null | undefined): string {
  if (grade === "PASS") return "grade-badge pass";
  if (grade === "WAIT") return "grade-badge wait";
  if (grade === "FAIL") return "grade-badge fail";
  return "grade-badge none";
}

export function GradePills({
  grade,
  dailyTrend,
  h4Trend,
  inMidRange,
  reasons,
}: {
  grade?: SetupGrade | null;
  dailyTrend?: TrendLabel | null;
  h4Trend?: TrendLabel | null;
  inMidRange?: boolean | null;
  reasons?: string[];
}) {
  if (!grade && !dailyTrend && !h4Trend && !(reasons && reasons.length)) return null;
  return (
    <div className="grade-row">
      {grade ? <span className={gradeClass(grade)}>{grade}</span> : null}
      {dailyTrend ? <span className="trend-pill">Daily: {dailyTrend}</span> : null}
      {h4Trend ? <span className="trend-pill">4H: {h4Trend}</span> : null}
      {inMidRange ? <span className="trend-pill chop">Mid-range chop</span> : null}
      {reasons && reasons.length > 0 ? <span className="grade-reasons">{reasons.slice(0, 3).join(" · ")}</span> : null}
    </div>
  );
}
