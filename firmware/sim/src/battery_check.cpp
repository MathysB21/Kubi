// Flat-battery check: does Kubi come back from flat cells, and only when he
// should? Runs the real BatteryMonitor and BatterySleepGuard (Battery.h).
//
//   powershell -ExecutionPolicy Bypass -File firmware/sim/battery_check.ps1
//
// The model is simple on purpose: a 5.2 Ah pack (open-circuit curve plus
// 0.1 ohm), a TP4056 (0.13 A below 2.9 V, else its full current up to 4.2 V)
// and the protection (cuts at 2.5 V; only the charger brings the cells back).
// The figures are datasheet or bench values, not a recording of the cube: it
// tests the decisions, it does not predict minutes.
//
// main.cpp's wiring of the two classes is repeated here in step(); keep it in
// line with checkBatterySleep(), checkFlatStart() and updateBattery().
#include "Battery.h"
#include <stdio.h>
#include <initializer_list>

struct Cube {
    // Pack
    double ah;                 // charge left, 0..5.2
    double chargerA;           // 0 = unplugged
    bool guarded;              // false = the firmware before 2026-12-29
    // Kubi
    enum { OFF, ASLEEP, RUNNING } mode = OFF;
    bool cut = false;
    BatteryMonitor mon;
    BatterySleepGuard guard = {};
    double t = 0, nextCheck = 0, nextRead = 0, startedAt = -1;
    int starts = 0, deaths = 0;
    double volts = 0;

    static double ocv(double ah) {
        static const double A[] = { 0,    0.02, 0.06, 0.12, 0.20, 0.35, 0.60, 1.3,  2.6,  3.9,  4.7,  5.2 };
        static const double V[] = { 2.40, 2.70, 2.95, 3.15, 3.30, 3.45, 3.61, 3.72, 3.82, 3.98, 4.10, 4.20 };
        if (ah <= 0) return V[0];
        for (int i = 1; i < 12; i++)
            if (ah < A[i]) return V[i - 1] + (V[i] - V[i - 1]) * (ah - A[i - 1]) / (A[i] - A[i - 1]);
        return V[11];
    }

    void start() { mode = RUNNING; starts++; startedAt = t; mon = BatteryMonitor(); nextRead = t + 10; }
    void sleep(bool charging) { mode = ASLEEP; guard.begin(charging); nextCheck = t + 60; }

    void step(double dt) {
        t += dt;
        if (cut && chargerA > 0) cut = false;
        double load = mode == RUNNING ? 0.30 : mode == ASLEEP ? 0.02 : 0.0;
        double rest = ocv(ah);
        double in = chargerA <= 0 ? 0 : rest < 2.9 ? 0.13 : chargerA;
        if (chargerA > 0 && rest + in * 0.1 > 4.2) in = (4.2 - rest) / 0.1;
        double net = cut ? 0 : in - load;
        ah += net * dt / 3600.0;
        if (ah > 5.2) ah = 5.2;
        if (ah < 0) ah = 0;
        volts = ocv(ah) + net * 0.1;

        if (!cut && volts <= 2.5 && net < 0) { // the protection lets go
            cut = true;
            if (mode != OFF) { mode = OFF; deaths++; }
            return;
        }
        if (cut) return;
        if (mode == OFF) {         // power just came (back) on
            if (!guarded || volts >= BATTERY_START_V) start();
            else sleep(true);
        } else if (mode == ASLEEP && t >= nextCheck) {
            nextCheck = t + 60;
            if (guard.readyToStart((float)volts)) start();
        } else if (mode == RUNNING && t >= nextRead) {
            nextRead = t + 2;
            mon.update((float)volts, (uint32_t)(t * 1000));
            if (mon.empty() || (guarded && mon.critical()))
                sleep(mon.state() != BATTERY_DRAINING || !mon.sure());
        }
    }
    void run(double seconds) { for (double e = t + seconds; t < e;) step(0.5); }
};

static int failures = 0;
static void check(bool ok, const char* what) {
    printf("  %s %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) failures++;
}
static Cube cube(double ah, double chargerA, bool guarded) {
    Cube c;
    c.ah = ah;
    c.chargerA = chargerA;
    c.guarded = guarded;
    return c;
}

int main() {
    for (double amps : { 0.5, 1.0 }) {
        printf("Protection tripped, then plugged in (%.1f A charger)\n", amps);
        Cube before = cube(0.01, amps, false), after = cube(0.01, amps, true);
        before.cut = after.cut = true;
        before.run(6 * 3600);
        after.run(6 * 3600);
        printf("  old: %d starts, %d deaths, %.2f V after 6 h\n", before.starts, before.deaths, before.volts);
        printf("  new: %d starts, %d deaths, %.2f V after 6 h, up after %.0f min\n",
               after.starts, after.deaths, after.volts, after.startedAt / 60);
        check(after.starts == 1 && after.deaths == 0 && after.mode == Cube::RUNNING, "starts once and stays up");
    }

    printf("Runs flat on battery, then plugged in after a while asleep\n");
    {
        Cube c = cube(0.5, 0, true);
        c.run(3 * 3600);
        check(c.mode == Cube::ASLEEP, "went to sleep when empty");
        c.run(1800);
        check(c.mode == Cube::ASLEEP && c.starts == 1, "does not wake without the charger");
        c.chargerA = 0.5;
        c.run(3 * 3600);
        printf("  back up at %.2f h, %.2f V\n", c.startedAt / 3600, c.volts);
        check(c.mode == Cube::RUNNING && c.starts == 2 && c.deaths == 0, "wakes on a weak 0.5 A port and stays up");
    }

    printf("Healthy cells\n");
    {
        Cube c = cube(3.0, 0, true);
        c.run(3600);
        check(c.starts == 1 && c.startedAt <= 1 && c.mode == Cube::RUNNING, "starts at once, no waiting");
    }

    printf("Guard on its own\n");
    {
        BatterySleepGuard g;
        g.begin(false);
        bool woke = false;
        for (int i = 0; i < 600; i++) woke |= g.readyToStart(3.36f + 0.09f * (1 - expf(-i / 30.0f)));
        check(!woke, "resting cells creeping up to 3.45 V do not wake him");
        g.begin(true);
        int n = 0;
        while (n < 1000 && !g.readyToStart(2.8f)) n++;
        check(n == 119, "a reading stuck low on the charger starts anyway after 2 h");
        g.begin(false);
        woke = false;
        for (int i = 0; i < 1000; i++) woke |= g.readyToStart(2.8f);
        check(!woke, "a flat cell without the charger never does");
        g.begin(false);
        check(g.readyToStart(0.2f), "no cells at all (ESP32's own USB): starts");
        g.begin(true);
        g.readyToStart(3.40f);
        g.readyToStart(3.30f);
        check(!g.charging, "unplugging is noticed");
    }

    printf(failures ? "\n%d check(s) FAILED\n" : "\nAll checks passed\n", failures);
    return failures ? 1 : 0;
}
