import assert from "node:assert/strict";
import {
  DAILY_STREAK_REWARDS,
  referralRewardForCount,
  resolveStreakClaimDay,
  streakReward,
  utcDateString,
} from "../engagement-engine.js";

const day = 24 * 60 * 60 * 1000;
const firstClaimAt = Date.parse("2026-12-20T10:00:00.000Z");

assert.equal(utcDateString(firstClaimAt), "2026-12-20");
assert.deepEqual(
  resolveStreakClaimDay({ streakDays: 0, lastStreakClaimDate: "", lastStreakClaimAt: null, now: firstClaimAt }),
  { alreadyClaimedToday: false, reset: true, today: "2026-12-20", day: 1 },
);
assert.equal(
  resolveStreakClaimDay({
    streakDays: 2,
    lastStreakClaimDate: "2026-12-20",
    lastStreakClaimAt: firstClaimAt,
    now: firstClaimAt + 10 * 60 * 60 * 1000,
  }).alreadyClaimedToday,
  true,
  "a UTC calendar day can be claimed only once",
);
assert.equal(
  resolveStreakClaimDay({
    streakDays: 2,
    lastStreakClaimDate: "2026-12-20",
    lastStreakClaimAt: { toMillis: () => firstClaimAt },
    now: firstClaimAt + day,
  }).day,
  3,
  "an on-time next-day claim advances the series",
);
assert.equal(
  resolveStreakClaimDay({
    streakDays: 4,
    lastStreakClaimDate: "2026-12-20",
    lastStreakClaimAt: firstClaimAt,
    now: firstClaimAt + 49 * 60 * 60 * 1000,
  }).day,
  1,
  "a gap longer than 48 hours resets the series",
);
assert.equal(
  resolveStreakClaimDay({
    streakDays: 7,
    lastStreakClaimDate: "2026-12-20",
    lastStreakClaimAt: firstClaimAt,
    now: firstClaimAt + day,
  }).day,
  1,
  "the seven-day reward series loops back to day one",
);
assert.equal(DAILY_STREAK_REWARDS.length, 7);
assert.equal(streakReward(3).wheelId, "wheel_free");
assert.equal(streakReward(5).discount, 10);
assert.equal(streakReward(7).balance, 30);
assert.throws(() => streakReward(0), RangeError);

assert.deepEqual([1, 2, 3, 4, 5, 6].map(referralRewardForCount), [25, 50, 100, 200, 250, 250]);
assert.throws(() => referralRewardForCount(0), RangeError);
assert.equal(referralRewardForCount(1.5), 25, "fractional legacy counters are normalized down to an integer");

console.log("Engagement engine tests passed: UTC streak timing, once-daily claims, 48-hour resets, seven-day cycling, and progressive referral rewards.");
