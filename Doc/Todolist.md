## March 22
目前遇到问题总结：

1. 针对 机器人宕机，应该写一个监听脚本，看看到底是不是agent和server的通讯断了，还是agent的decision_maker根本没有起作用？
    1. server配置有没有可能错？
4. 有一很重要的事情就是我们得搞清楚server传回来的see模块是怎么获取数据的，这个锥形视角究竟是怎么样的？
    1. 在server配置里加入头的pitch and yaw关节，并后续在decision maker里实现对其控制。 （坐标变换）
    2. 视野的真实性？到底是不是锥形视野。


2. 现在的carry_ball()执行逻辑还是得改，后续我们的策略部署肯定也是在decision_maker 和 skill_manager（）里改，可以提前规划起来；
   1.  能不能给负的v_cmd；  
3. 现在注意到server的可视化界面比赛时间是不显示的，那么应该判断这个东西是没有写，还是没有显示？
   1. DEBUG。


5. 因为我们的agent每个都有自己的分工和role，所以后续再写agent的时候，应该实例化的时候要加role参数。


## March 24 
 上述问题依旧没有解决，亟待解决

 目前的工作进度是：

 尝试规范化piplus的植入，实现对server的最小改动，只是增加了robot.xml和meshes文件夹，并把piplus的sensor joints顺序定义为isaacgym onnx model需要的20维顺序。