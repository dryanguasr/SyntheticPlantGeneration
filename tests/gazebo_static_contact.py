"""Optional Gazebo Harmonic check: drop a probe onto a static LOD 2 husk.

Run with python3 tests/gazebo_static_contact.py <model directory>. No GUI,
plugins from the robot project, sensors for rendering or data collection.
"""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import xml.etree.ElementTree as ET


def probe_model(directory: Path):
    identity = json.loads((directory / "identity.json").read_text(encoding="utf-8"))
    targets = [o for o in identity["organs"] if o["kind"] == "calyx" and o["collision"]]
    if not targets:
        raise ValueError("Use an LOD 2 model with at least one calyx")
    target = max(targets, key=lambda o: o["center_m"][2] + o["collision_radius_m"])
    x, y, z = target["center_m"]
    # Short vertical drop in reduced gravity gives the listener time to connect.
    z += target["collision_radius_m"] + 0.003 + 0.005
    world = ET.fromstring(f"""
    <sdf version="1.9"><world name="static_contact">
      <gravity>0 0 -0.02</gravity>
      <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
      <plugin filename="gz-sim-contact-system" name="gz::sim::systems::Contact"/>
      <include><uri/></include>
      <model name="probe"><pose>{x} {y} {z} 0 0 0</pose><link name="link">
        <collision name="probe_ball"><geometry><sphere><radius>0.003</radius></sphere></geometry></collision>
        <sensor name="contact" type="contact">
          <contact><collision>probe_ball</collision><topic>/probe_contact</topic></contact>
          <always_on>true</always_on>
        </sensor>
      </link></model>
    </world></sdf>""")
    world.find(".//uri").text = directory.resolve().as_uri()
    env = dict(os.environ, GZ_PARTITION=f"static_probe_{os.getpid()}", GZ_IP="127.0.0.1")
    with tempfile.TemporaryDirectory() as temp:
        sdf = Path(temp) / "contact.sdf"
        ET.ElementTree(world).write(sdf, encoding="utf-8")
        log = Path(temp) / "probe.txt"
        with log.open("w", encoding="utf-8") as stream:
            listener = subprocess.Popen(
                ["gz", "topic", "-e", "-t", "/probe_contact", "-d", "4"],
                env=env, stdout=stream,
            )
            try:
                subprocess.run(["gz", "sim", "-s", "-r", "--iterations", "1800", str(sdf)],
                               env=env, check=True, timeout=30)
                listener.wait(timeout=10)
            finally:
                if listener.poll() is None:
                    listener.terminate()
                    listener.wait(timeout=5)
        contacts = log.read_text(encoding="utf-8")
    if not any(target["collision"] in event and "probe_ball" in event
               for event in contacts.split("contact {")):
        raise RuntimeError(f"Expected contact with {target['collision']}. First messages: {contacts[:800]}")
    print("Gazebo contact:", target["collision"], "and probe_ball")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    probe_model(parser.parse_args().directory)
