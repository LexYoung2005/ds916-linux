#!/bin/bash
app_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
printf '\nDS916：启用 CPU 封装功耗读取\n'
printf '仅允许当前用户组读取 CPU 能量计数器，不修改功耗限制或频率。\n\n'
/usr/bin/sudo /usr/bin/python3 "$app_dir/install_cpu_power_access.py" --uid "$1"
result=$?
if [ "$result" -eq 0 ]; then
    printf '\n完成。副屏将在下一次传感器采样后显示 CPU 功耗。\n'
else
    printf '\n授权未完成，其他监控项目仍可正常使用。\n'
fi
printf '\n按回车关闭。'
read -r response
exit "$result"
