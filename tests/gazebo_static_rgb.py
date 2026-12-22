"""Optional Gazebo Harmonic RGB check, framed for the field plant at seed 73.

Run with python3 tests/gazebo_static_rgb.py <model directory> <new image.png>.
Uses the native Linux camera and transport bindings. No GUI or Blender.
"""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from gazebo_capture import png


def capture_model(directory: Path, output: Path):
    if output.exists():
        raise FileExistsError(output)
    os.environ.update(GZ_PARTITION=f"static_rgb_{os.getpid()}", GZ_IP="127.0.0.1")
    os.environ.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
    from gz.transport13 import Node
    from gz.msgs10.image_pb2 import Image

    world = ET.fromstring("""
    <sdf version="1.9"><world name="field_preview">
      <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
      <plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors">
        <render_engine>ogre2</render_engine>
      </plugin>
      <scene><ambient>0.58 0.63 0.67 1</ambient><background>0.69 0.74 0.78 1</background></scene>
      <light type="directional" name="sun">
        <cast_shadows>true</cast_shadows><diffuse>0.9 0.88 0.79 1</diffuse>
        <direction>0.5 0.3 -0.6</direction>
      </light>
      <include><uri/></include>
      <model name="ground"><static>true</static><link name="link"><visual name="floor">
        <pose>0 0 -0.01 0 0 0</pose><geometry><box><size>40 40 0.02</size></box></geometry>
        <material><ambient>0.36 0.31 0.25 1</ambient><diffuse>0.36 0.31 0.25 1</diffuse></material>
      </visual></link></model>
      <model name="viewer"><pose>1.6 -2.2 1.25 0 0.20 2.20</pose><static>true</static>
        <link name="link"><sensor name="plant" type="camera">
          <camera>
            <horizontal_fov>0.90</horizontal_fov>
            <image><width>800</width><height>720</height></image>
            <clip><near>0.1</near><far>30</far></clip><visibility_mask>1073741823</visibility_mask>
          </camera>
          <always_on>true</always_on><update_rate>1</update_rate><topic>/preview</topic>
        </sensor></link>
      </model>
    </world></sdf>""")
    world.find(".//uri").text = directory.resolve().as_uri()
    node = Node()
    image = None

    def receive(msg):
        nonlocal image
        if msg.pixel_format_type == 3 and msg.header.stamp.sec >= 1:
            image = (msg.width, msg.height, bytes(msg.data), msg.step)

    if not node.subscribe(Image, "/preview", receive):
        raise RuntimeError("Cannot subscribe to the Gazebo RGB camera")
    with tempfile.TemporaryDirectory() as temp:
        sdf = Path(temp) / "preview.sdf"
        ET.ElementTree(world).write(sdf, encoding="utf-8")
        subprocess.run(["gz", "sim", "-s", "-r", "--headless-rendering", "--iterations", "2200", str(sdf)],
                       check=True, timeout=45)
    if image is None:
        raise RuntimeError("No RGB image received after camera warm-up")
    with output.open("xb") as stream:
        stream.write(png(*image))
    print("Gazebo RGB", image[:2], output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("output", type=Path)
    capture_model(**vars(parser.parse_args()))
