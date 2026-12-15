import assert from "node:assert/strict";
import { WheelError } from "../wheel-engine.js";
import { createWheelService } from "../wheel-service.js";

function cloneValue(value) {
  if (Array.isArray(value)) return value.map(cloneValue);
  if (value && typeof value === "object") {
    if (typeof value.toMillis === "function") return value.toMillis();
    const result = {};
    for (const [key, item] of Object.entries(value)) {
      if (key === "updatedAt") continue;
      result[key] = cloneValue(item);
    }
    return result;
  }
  return value;
}

class FakeFirestore {
  documents = new Map();

  doc(path) {
    const normalized = String(path).replace(/^\/+|\/+$/g, "");
    return {
      path: normalized,
      collection: (name) => ({ doc: (id) => this.doc(`${normalized}/${name}/${id}`) }),
    };
  }

  seed(path, value) {
    this.documents.set(path, cloneValue(value));
  }

  async runTransaction(callback) {
    const writes = [];
    const transaction = {
      get: async (ref) => {
        const value = this.documents.get(ref.path);
        return {
          exists: value !== undefined,
          data: () => value === undefined ? undefined : cloneValue(value),
        };
      },
      getAll: async (...refs) => Promise.all(refs.map(async (ref) => {
        const value = this.documents.get(ref.path);
        return {
          exists: value !== undefined,
          data: () => value === undefined ? undefined : cloneValue(value),
        };
      })),
      set: (ref, value) => writes.push({ kind: "set", path: ref.path, value }),
      update: (ref, value) => writes.push({ kind: "update", path: ref.path, value }),
    };
    const result = await callback(transaction);
    for (const write of writes) {
      if (write.kind === "set") this.documents.set(write.path, cloneValue(write.value));
      else {
        const current = this.documents.get(write.path);
        if (!current) throw new Error(`Missing fake document: ${write.path}`);
        Object.assign(current, cloneValue(write.value));
      }
    }
    return result;
  }
}

const now = 1_800_000_000_000;
const db = new FakeFirestore();
const service = createWheelService({
  db,
  now: () => now,
  randomInt: () => 0,
  generatePromoCode: () => "WHEEL1234567890",
});
const baseSector = { id: "winner", label: "Prize", weight: 1, color: "#14C765", textColor: "#fff" };

db.seed("config/store", {
  wheels: [
    {
      id: "paid", title: "Paid", active: true, accessMode: "paid", paidCost: 10, price: 10, cooldownSeconds: 0,
      sectors: [
        { ...baseSector, prizeType: "balance", prizeValue: 5 },
        { ...baseSector, id: "empty", prizeType: "nothing", prizeValue: 0 },
      ],
    },
    {
      id: "item", title: "Item", active: true, accessMode: "free", freeAttempts: 1, cooldownSeconds: 0,
      sectors: [{ ...baseSector, prizeType: "free_item", prizeValue: 3, prizeMeta: { productId: "skins", quantity: 3 } }, { ...baseSector, id: "empty", prizeType: "nothing" }],
    },
    {
      id: "balance-promo", title: "Balance promo", active: true, accessMode: "free", cooldownSeconds: 0,
      sectors: [{ ...baseSector, prizeType: "balance_promo", prizeValue: { type: "balance", amount: 15 } }, { ...baseSector, id: "empty", prizeType: "nothing" }],
    },
  ],
  ranks: [],
  products: [{ id: "skins", title: "Скины" }],
  promos: [],
});
db.seed("users/customer", { id: "customer", role: "user", balance: 50, rank: "none", wheelBonusSpins: { paid: 1 } });
db.seed("users/item-customer", { id: "item-customer", role: "user", balance: 0, rank: "none" });
db.seed("users/balance-customer", { id: "balance-customer", role: "user", balance: 0, rank: "none" });

const paid = await service.spin({ uid: "customer", body: { wheelId: "paid", count: 2 } });
assert.equal(paid.totalCost, 10);
assert.equal(paid.balanceAfterCost, 40);
assert.equal(paid.balance, 50);
assert.equal(paid.remainingBonusSpins, 0);
assert.equal(db.documents.get("users/customer").wheelSpinHistory.length, 2);

const item = await service.spin({ uid: "item-customer", body: { wheelId: "item", count: 1 } });
assert.equal(item.rewardResult.quantity, 3);
assert.equal(db.documents.get("users/item-customer").wheelItemCredits.skins, 3);

const balancePromo = await service.spin({ uid: "balance-customer", body: { wheelId: "balance-promo", count: 1 } });
assert.equal(balancePromo.balance, 15, "balance promo prizes credit the profile directly instead of creating an unusable code");
assert.equal(db.documents.get("users/balance-customer").balance, 15);
assert.equal([...db.documents.keys()].some((key) => key.startsWith("promoCodes/")), false);

await assert.rejects(
  service.spin({ uid: "customer", body: { wheelId: "missing-wheel", count: 1 } }),
  (error) => error instanceof WheelError && error.status === 404,
);

console.log("Wheel service unit tests passed: atomic profile balance, Advent bonus, item credits, balance promo, and validation paths.");
