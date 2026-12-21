"""ROS 2 브리지: /clock, /amrN/odom 을 OmniGraph로 발행한다.
실행 전에 `source /opt/ros/jazzy/setup.bash` 가 되어 있어야 한다(librcutils 로딩)."""


def add_ros_graph(amr_paths: list[str]) -> None:
    import omni.graph.core as og
    from isaacsim.core.utils.extensions import enable_extension

    enable_extension("isaacsim.ros2.bridge")
    nodes = [("tick", "omni.graph.action.OnPlaybackTick"),
             ("simtime", "isaacsim.core.nodes.IsaacReadSimulationTime"),
             ("clock", "isaacsim.ros2.bridge.ROS2PublishClock")]
    values, conns = [], [("tick.outputs:tick", "clock.inputs:execIn"),
                         ("simtime.outputs:simulationTime", "clock.inputs:timeStamp")]
    for i, path in enumerate(amr_paths, 1):
        c, p = f"odomc{i}", f"odom{i}"
        nodes += [(c, "isaacsim.core.nodes.IsaacComputeOdometry"), (p, "isaacsim.ros2.bridge.ROS2PublishOdometry")]
        values += [(f"{c}.inputs:chassisPrim", [path]), (f"{p}.inputs:nodeNamespace", f"amr{i}"),
                   (f"{p}.inputs:odomFrameId", f"amr{i}/odom"), (f"{p}.inputs:chassisFrameId", f"amr{i}/base_link")]
        conns += [("tick.outputs:tick", f"{c}.inputs:execIn"), (f"{c}.outputs:execOut", f"{p}.inputs:execIn"),
                  (f"{c}.outputs:linearVelocity", f"{p}.inputs:linearVelocity"),
                  (f"{c}.outputs:angularVelocity", f"{p}.inputs:angularVelocity"),
                  (f"{c}.outputs:position", f"{p}.inputs:position"),
                  (f"{c}.outputs:orientation", f"{p}.inputs:orientation"),
                  ("simtime.outputs:simulationTime", f"{p}.inputs:timeStamp")]
    og.Controller.edit({"graph_path": "/World/ROS", "evaluator_name": "execution"},
                       {og.Controller.Keys.CREATE_NODES: nodes, og.Controller.Keys.SET_VALUES: values,
                        og.Controller.Keys.CONNECT: conns})
