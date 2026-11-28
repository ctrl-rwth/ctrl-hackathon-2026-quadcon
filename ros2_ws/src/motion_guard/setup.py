from glob import glob

from setuptools import setup

package_name = "motion_guard"

setup(
    name=package_name,
    version="0.1.0",
    packages=[package_name],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/" + package_name]),
        ("share/" + package_name, ["package.xml"]),
        ("share/" + package_name + "/config", glob("config/*.yaml")),
        ("share/" + package_name + "/launch", glob("launch/*.launch.py")),
    ],
    install_requires=["setuptools"],
    zip_safe=True,
    maintainer="Team QuadCon",
    description="Safety layer between navigation and the Unitree B2.",
    license="Apache-2.0",
    tests_require=["pytest"],
    entry_points={
        "console_scripts": [
            "guard_node = motion_guard.guard_node:main",
            "sport_bridge = motion_guard.sport_bridge:main",
            "fake_obstacle = motion_guard.fake_obstacle:main",
            "guard_view = motion_guard.guard_view:main",
            "demo_wall = motion_guard.demo_wall:main",
        ],
    },
)
