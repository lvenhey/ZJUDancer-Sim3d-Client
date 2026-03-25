import os
import numpy as np
from mujococodebase.skills.skill import Skill
from mujococodebase.utils.math_ops import MathOps
from mujococodebase.utils.neural_network import run_network, load_network
from scipy.spatial.transform import Rotation as R

class WalkPiPlus(Skill):
    def __init__(self, agent):
        super().__init__(agent)
        
        self.joint_nominal_position =  self.agent.robot.joint_nominal_position[:20]

        self.previous_action = np.zeros(len(self.agent.robot.ROBOT_MOTORS)-3)

        self.model = load_network(model_path=os.path.join(os.path.dirname(__file__), "pi_plus_amp_1201_policy_1.onnx"))

        # Action scaling
        self.action_scale = 0.25  # actionScale_

        # PD gains for each joint (20 joints)
        self.kp = np.array([
            80, 30, 80, 30, 80, 30,80,30,80,30,80,30,80,30,80,30,60,60,60,60,
        ])
        self.kd = np.array([
            1.1, 0.6, 1.1, 0.6, 1.1, 0.6, 1.1, 0.6, 1.1, 0.6, 1.1, 0.6, 1.1, 0.6, 1.1, 0.6, 1.2,1.2,1.2,1.2,
        ])

        # Frame stack configuration
        self.total_policy_dofs = 20
        self.frame_stack = 5  # frameStack_
        self.num_single_obs = 9 + 3 * self.total_policy_dofs  # 9 + 3*20 = 69

        # History buffer for frame stacking (FIFO: oldest first, newest last)
        self.hist_obs = np.zeros((self.frame_stack, self.num_single_obs))




    def execute(self, reset: bool, target_2d: list, is_target_absolute: bool,
                orientation: float = None, is_orientation_absolute: bool = True) -> bool:

        robot = self.agent.robot
        world = self.agent.world

        # Reset history buffer if this is a new skill execution
        if reset:
            self.hist_obs = np.zeros((self.frame_stack, self.num_single_obs))
            self.previous_action = np.zeros(self.total_policy_dofs)

        # --- Convert target position to velocity command ---
        if is_target_absolute:
            raw_target = np.array(target_2d) - world.global_position[:2]
            velocity = MathOps.rotate_2d_vec(raw_target, -robot.global_orientation_euler[2], is_rad=False)
        else:
            velocity = np.array(target_2d, dtype=float)

        target_dist = np.linalg.norm(velocity[:2])
        target_angle_rad = np.deg2rad(MathOps.vector_angle(velocity)) if target_dist > 0.01 else 0.0

        # Forward speed: walk forward even when not perfectly aligned (edge walk + turn)
        alignment = np.cos(target_angle_rad)
        if alignment > 0:
            vx = np.clip(target_dist * alignment, 0.0, 1.0)
        else:
            # Target is behind: give small forward speed so robot walks while turning
            vx = min(0.3, target_dist * 0.3)

        # Lateral speed
        vy = np.clip(target_dist * np.sin(target_angle_rad), -0.5, 0.5)

        # Turning: prioritize facing the target; only use orientation when close
        if target_dist < 0.3 and orientation is not None:
            if is_orientation_absolute:
                rel_orientation = np.deg2rad(MathOps.normalize_deg(orientation - robot.global_orientation_euler[2]))
            else:
                rel_orientation = np.deg2rad(orientation)
        else:
            rel_orientation = target_angle_rad

        rel_orientation = np.clip(rel_orientation, -1.0, 1.0)

        # calculate the command velocity for the policy dribblr ball
        cmd_vel = np.array([vx, vy, rel_orientation])

        # Get all joint states from robot (XML has 23 motors, but policy only uses first 20)
        all_joint_positions = np.array(list(robot.motor_positions.values()))  # degrees, 23 values
        all_joint_speeds = np.array(list(robot.motor_speeds.values()))  # degrees/s, 23 values

        # Only use first 20 joints for policy (exclude wrist joints)
        joint_positions_20 = all_joint_positions[:20]  # First 20 joints
        joint_speeds_20 = all_joint_speeds[:20]  # First 20 joints

        # Convert to radians
        q = np.deg2rad(joint_positions_20) - self.joint_nominal_position  # Relative position to nominal
        dq = np.deg2rad(joint_speeds_20)

        # Get base angular velocity (gyroscope) in radians/s
        base_ang_vel = np.deg2rad(robot.gyroscope)  # [roll_rate, pitch_rate, yaw_rate]

        # Get projected gravity vector
        orientation_quat_inv = R.from_quat(robot._global_cheat_orientation).inv()
        projected_gravity = orientation_quat_inv.apply(np.array([0.0, 0.0, -1.0]))


        # Construct single frame observation following AMP policy order:

        single_obs = np.concatenate([
            base_ang_vel,  # 3 dims
            projected_gravity,  # 3 dims
            cmd_vel,         # 3 dims
            q,              # 20 dims (绝对位置)
            dq,              # 20 dims
            self.previous_action  # 20 dims
        ])
        # Total: 69 dims
        # print(f"Single frame observation: {single_obs}")
        # Clip single observation
        single_obs = np.clip(single_obs, -10.0, 10.0)

        # Update history buffer (FIFO: shift left and append new observation)
        # Roll the buffer to shift old observations left, newest goes to the end
        self.hist_obs = np.roll(self.hist_obs, -1, axis=0)
        self.hist_obs[-1] = single_obs

        # Flatten history buffer for network input: [oldest_frame, ..., newest_frame]
        # Shape: (5, 69) -> (345,)
        final_obs_input = self.hist_obs.flatten()

        # Run neural network (outputs 20 joint actions)
        nn_action = run_network(obs=final_obs_input, model=self.model)

        # Scale action output
        scaled_action = nn_action * self.action_scale

        # Compute target joint positions for all 20 joints
        target_joint_positions = self.joint_nominal_position + scaled_action

        # Store action for next observation
        self.previous_action = nn_action

        # Send commands to all 20 joints
        for idx, target in enumerate(target_joint_positions):
            robot.set_motor_target_position(
                robot.ROBOT_MOTORS[idx],
                np.rad2deg(target),
                kp=self.kp[idx],
                kd=self.kd[idx]
            )

        for idx in range(20, len(robot.ROBOT_MOTORS)):
            robot.set_motor_target_position(
                robot.ROBOT_MOTORS[idx],
                0.0,
                kp=80,
                kd=1.1
            )

        return False  # Walking skill never finishes

    def is_ready(self, *args, **kwargs) -> bool:
        return True

