export STYLE='请用动词加目标。键盘任务用英文键名（如 ArrowLeft、Space）加动作目的，一次一个键。鼠标任务只描述可见对象特征。禁止行列、编号及位置。'
"$PY" -Bu autoplay46.py "$1" dock,lights,mine,runner,target 14 "${2:-1}" --reuse
