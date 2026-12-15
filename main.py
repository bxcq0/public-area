"""交接台（本地文档查看器）入口。

用法：
    pyw -3 main.py                # 双击运行（run.bat 就是这句，无黑窗）
    py -3 main.py                 # 命令行运行，能看到报错
    py -3 main.py --data-dir D:\\data\\公共区    # 临时指定数据目录（不覆盖已保存配置）
"""
from public_area.ui import main

if __name__ == "__main__":
    main()
