"""B2'yi kendi MuJoCo'nda, Docker ve DDS olmadan ayağa kaldırır.

Kit'teki iki parçanın birleşimi:
  - stand_b2.py'nin yaptığı: hedef açıları (q_des) zamanla yatış pozundan duruş pozuna kaydırmak
  - bridge'in (unitree_sdk2py_bridge.LowCmdHandler) yaptığı: tau = tau_ff + Kp (q_des - q) + Kd (dq_des - dq)
Kazançlar ve pozlar Unitree'nin b2_stand_example.py dosyasından alındı.

usage:  python b2_stand_native.py ~/unitree_mujoco/unitree_robots/b2/scene.xml
        (--headless: pencere açmadan 6 s simüle eder, gövde yüksekliğini yazar)
"""
import sys
import time

import mujoco
import numpy as np

SCENE = sys.argv[1]
HEADLESS = "--headless" in sys.argv

KP, KD = 1000.0, 10.0                     # b2_stand_example.py
# Eklem sırası: FR, FL, RR, RL; her bacakta hip, thigh, calf
POSE_CROUCH = np.array([0.0, 1.36, -2.65, 0.0, 1.36, -2.65,
                        -0.2, 1.36, -2.65, 0.2, 1.36, -2.65])   # targetPos_1
POSE_STAND = np.array([0.0, 0.67, -1.3] * 4)                     # targetPos_2
T1, T2 = 1.0, 1.8   # faz süreleri [s]: örnekte 500 ve 900 adım, 500 Hz (dt = 0.002 s)
T_WAIT = 1.0        # kit'teki gibi: önce robot serbestçe düşsün, sonra kalksın

model = mujoco.MjModel.from_xml_path(SCENE)
data = mujoco.MjData(model)
model.opt.timestep = 0.005                # kit'in sim.py'si ile aynı
n = model.nu                              # 12 motor
q_start = None


def q_des_at(t):
    """Hedef açılar: başlangıç -> çömelme -> ayakta duruş, doğrusal interpolasyon."""
    s = t - T_WAIT
    if s < T1:
        a = s / T1
        return (1 - a) * q_start + a * POSE_CROUCH
    s -= T1
    a = min(s / T2, 1.0)
    return (1 - a) * POSE_CROUCH + a * POSE_STAND


def control():
    global q_start
    q = data.sensordata[:n]               # jointpos sensörleri (bridge ile aynı indeksler)
    dq = data.sensordata[n:2 * n]         # jointvel sensörleri
    if data.time < T_WAIT:
        data.ctrl[:] = 0.0                # tork yok: Yol 1'deki çöküş
        return
    if q_start is None:
        q_start = q.copy()                # örnekteki firstRun: o anki açıdan başla
    tau = KP * (q_des_at(data.time) - q) + KD * (0.0 - dq)   # tau_ff = 0
    lo, hi = model.actuator_ctrlrange.T
    data.ctrl[:] = np.clip(tau, lo, hi)   # tork limitleri: ±200 / ±300 N·m


if HEADLESS:
    steps_per_s = round(1.0 / model.opt.timestep)
    for k in range(1, 6 * steps_per_s + 1):
        control()
        mujoco.mj_step(model, data)
        if k % (steps_per_s // 2) == 0:
            print(f"t={data.time:4.1f} s  gövde yüksekliği z={data.qpos[2]:.3f} m")
else:
    import mujoco.viewer
    with mujoco.viewer.launch_passive(model, data) as viewer:
        while viewer.is_running():
            start = time.perf_counter()
            control()
            mujoco.mj_step(model, data)
            viewer.sync()
            rest = model.opt.timestep - (time.perf_counter() - start)
            if rest > 0:
                time.sleep(rest)
