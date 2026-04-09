import tkinter as tk
from tkinter import ttk, messagebox, filedialog
import serial.tools.list_ports
import threading
import time
import pandas as pd
import os
from datetime import datetime

# 导入自定义模块
from infusion_pump_control import InfusionPump
from spectrometer import SpectrometerController
from temperature_controller import TemperatureController
from Bayesian_optimizer import FlowReactionOptimizerAPI, OptimizationMode

class FlowReactionOptimizerGUI:
    """流动化学反应优化GUI主程序"""

    def __init__(self, root):
        self.root = root
        self.root.title("流动化学反应贝叶斯优化系统")
        self.root.geometry("1200x800")

        self.manual_optimize_button = None
        self.manual_execute_button = None
        self.manual_record_button = None
        self.auto_start_button = None
        self.auto_stop_button = None

        # 设备控制器
        self.pump_a = None
        self.pump_b = None
        self.temp_controller = None
        self.uv_controller = None

        # 优化API
        self.optimizer_api = FlowReactionOptimizerAPI()

        # 数据管理
        self.current_csv_path = None

        # 自动优化相关
        self.auto_optimization_running = False
        self.auto_thread = None
        self.residence_time = 1.0  # 默认保留时间

        # 更新线程
        self.update_threads = {}
        self.update_running = {}

        # 系统就绪状态
        self.system_ready = False

        # 设备状态缓存 (防止仪器响应为空时数据丢失)
        self.uv_lamp_on = False
        self.pump_a_running = False
        self.pump_b_running = False
        self.temp_running = False
        
        # 泵数据缓存
        self.pump_a_flow_cache = 0.0
        self.pump_a_pressure_cache = 0.0
        self.pump_a_status_cache = False
        
        self.pump_b_flow_cache = 0.0
        self.pump_b_pressure_cache = 0.0
        self.pump_b_status_cache = False
        
        # 温度数据缓存
        self.temp_actual_cache = 25.0
        self.temp_set_cache = 25.0
        self.temp_status_cache = False
        
        # UV数据缓存
        self.uv_lamp_status_cache = False
        self.uv_absorbance_cache = 0.0

        # 创建GUI
        self.create_connection_interface()

    def create_connection_interface(self):
        """创建连接界面"""
        # 主框架
        main_frame = ttk.Frame(self.root, padding="20")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))

        # 标题
        title_label = ttk.Label(main_frame, text="流动化学反应贝叶斯优化系统",
                               font=("Arial", 18, "bold"))
        title_label.grid(row=0, column=0, columnspan=4, pady=(0, 30))

        # 设备连接区域
        devices_frame = ttk.LabelFrame(main_frame, text="设备连接设置", padding="15")
        devices_frame.grid(row=1, column=0, columnspan=4, sticky=(tk.W, tk.E), pady=(0, 20))

        # 泵A
        ttk.Label(devices_frame, text="泵A串口:").grid(row=0, column=0, padx=(0, 10))
        self.pump_a_port_var = tk.StringVar()
        self.pump_a_port_combo = ttk.Combobox(devices_frame, textvariable=self.pump_a_port_var, width=15)
        self.pump_a_port_combo.grid(row=0, column=1, padx=(0, 20))

        # 泵B
        ttk.Label(devices_frame, text="泵B串口:").grid(row=0, column=2, padx=(0, 10))
        self.pump_b_port_var = tk.StringVar()
        self.pump_b_port_combo = ttk.Combobox(devices_frame, textvariable=self.pump_b_port_var, width=15)
        self.pump_b_port_combo.grid(row=0, column=3, padx=(0, 20))

        # 温度控制器
        ttk.Label(devices_frame, text="温度控制器串口:").grid(row=1, column=0, padx=(0, 10), pady=(10, 0))
        self.temp_port_var = tk.StringVar()
        self.temp_port_combo = ttk.Combobox(devices_frame, textvariable=self.temp_port_var, width=15)
        self.temp_port_combo.grid(row=1, column=1, padx=(0, 20), pady=(10, 0))

        # UV光谱仪
        ttk.Label(devices_frame, text="UV光谱仪串口:").grid(row=1, column=2, padx=(0, 10), pady=(10, 0))
        self.uv_port_var = tk.StringVar()
        self.uv_port_combo = ttk.Combobox(devices_frame, textvariable=self.uv_port_var, width=15)
        self.uv_port_combo.grid(row=1, column=3, padx=(0, 20), pady=(10, 0))

        # 按钮区域
        buttons_frame = ttk.Frame(main_frame)
        buttons_frame.grid(row=2, column=0, columnspan=4, pady=(20, 0))

        self.scan_button = ttk.Button(buttons_frame, text="扫描串口", command=self.scan_ports)
        self.scan_button.grid(row=0, column=0, padx=(0, 20))

        self.connect_button = ttk.Button(buttons_frame, text="连接设备", command=self.connect_devices)
        self.connect_button.grid(row=0, column=1)

        # 扫描初始串口
        self.scan_ports()

        # 配置网格权重
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(0, weight=1)

    def scan_ports(self):
        """扫描可用串口"""
        ports = serial.tools.list_ports.comports()
        port_list = [port.device for port in ports]

        self.pump_a_port_combo['values'] = port_list
        self.pump_b_port_combo['values'] = port_list
        self.temp_port_combo['values'] = port_list
        self.uv_port_combo['values'] = port_list

        if port_list:
            # 默认选择第一个
            self.pump_a_port_combo.current(0)
            self.pump_b_port_combo.current(0)
            self.temp_port_combo.current(0)
            self.uv_port_combo.current(0)

    def connect_devices(self):
        """连接所有设备"""
        try:
            # 获取选择的串口
            pump_a_port = self.pump_a_port_var.get()
            pump_b_port = self.pump_b_port_var.get()
            temp_port = self.temp_port_var.get()
            uv_port = self.uv_port_var.get()

            if not all([pump_a_port, pump_b_port, temp_port, uv_port]):
                messagebox.showerror("错误", "请选择所有设备的串口")
                return

            # 连接泵A
            self.pump_a = InfusionPump("A", pump_a_port)
            if not self.pump_a.connect():
                raise Exception("泵A连接失败")

            # 连接泵B
            self.pump_b = InfusionPump("B", pump_b_port)
            if not self.pump_b.connect():
                raise Exception("泵B连接失败")

            # 连接温度控制器
            self.temp_controller = TemperatureController(temp_port)
            if not self.temp_controller.connect():
                raise Exception("温度控制器连接失败")

            # 连接UV光谱仪
            self.uv_controller = SpectrometerController(uv_port)
            if not self.uv_controller.connect():
                raise Exception("UV光谱仪连接失败")

            # 初始化设备状态
            self.initialize_devices()

            # 切换到主界面
            self.create_main_interface()

        except Exception as e:
            messagebox.showerror("连接失败", f"设备连接失败: {str(e)}")

    def initialize_devices(self):
        """初始化设备状态"""
        try:
            # 停止温度控制器并设置温度为1°C
            self.temp_controller.stop_heating()
            self.temp_controller.set_temperature(1.0)

            # 停止泵A和泵B
            self.pump_a.stop_pump()
            self.pump_b.stop_pump()

            # 设置UV为单波长254nm模式
            self.uv_controller.set_wavelength1(254)
            self.uv_controller.set_wavelength2(0)  # 单波长模式

            messagebox.showinfo("初始化完成", "设备已初始化：\n- 温度控制器停止并设置为1°C\n- 泵A和泵B已停止\n- UV设置为单波长254nm模式")

        except Exception as e:
            messagebox.showwarning("初始化警告", f"设备初始化部分失败: {str(e)}")

    def create_main_interface(self):
        """创建主界面"""
        # 清除连接界面
        for widget in self.root.winfo_children():
            widget.destroy()

        # 创建选项卡
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # 仪器选项卡
        self.create_instruments_tab()

        # 数据管理选项卡
        self.create_data_management_tab()

        # 贝叶斯优化选项卡
        self.create_bayesian_optimization_tab()

        # 启动状态更新线程
        self.start_status_updates()

    def create_instruments_tab(self):
        """创建仪器选项卡"""
        instruments_frame = ttk.Frame(self.notebook, padding="10")
        self.notebook.add(instruments_frame, text="仪器控制")

        # 泵A控制
        pump_a_frame = ttk.LabelFrame(instruments_frame, text="泵A控制", padding="10")
        pump_a_frame.grid(row=0, column=0, sticky=(tk.W, tk.E), padx=(0, 10), pady=(0, 10))

        # 泵A流速设置
        ttk.Label(pump_a_frame, text="流速 (mL/min):").grid(row=0, column=0, padx=(0, 5))
        self.pump_a_flow_var = tk.StringVar(value="0.0")
        self.pump_a_flow_entry = ttk.Entry(pump_a_frame, textvariable=self.pump_a_flow_var, width=10)
        self.pump_a_flow_entry.grid(row=0, column=1, padx=(0, 10))

        self.pump_a_set_flow_button = ttk.Button(pump_a_frame, text="设置流速",
                                                command=lambda: self.set_pump_flow('A'))
        self.pump_a_set_flow_button.grid(row=0, column=2, padx=(0, 10))

        # 泵A启停
        self.pump_a_start_button = ttk.Button(pump_a_frame, text="启动",
                                             command=lambda: self.start_pump('A'))
        self.pump_a_start_button.grid(row=0, column=3, padx=(0, 5))

        self.pump_a_stop_button = ttk.Button(pump_a_frame, text="停止",
                                            command=lambda: self.stop_pump('A'))
        self.pump_a_stop_button.grid(row=0, column=4)

        # 泵A状态显示
        self.pump_a_status_var = tk.StringVar(value="未运行")
        ttk.Label(pump_a_frame, text="状态:").grid(row=1, column=0, padx=(0, 5), pady=(10, 0))
        ttk.Label(pump_a_frame, textvariable=self.pump_a_status_var).grid(row=1, column=1, pady=(10, 0))

        self.pump_a_flow_display_var = tk.StringVar(value="0.0 mL/min")
        ttk.Label(pump_a_frame, text="当前流速:").grid(row=1, column=2, padx=(0, 5), pady=(10, 0))
        ttk.Label(pump_a_frame, textvariable=self.pump_a_flow_display_var).grid(row=1, column=3, pady=(10, 0))

        self.pump_a_pressure_var = tk.StringVar(value="0.0 MPa")
        ttk.Label(pump_a_frame, text="压力:").grid(row=1, column=4, padx=(0, 5), pady=(10, 0))
        ttk.Label(pump_a_frame, textvariable=self.pump_a_pressure_var).grid(row=1, column=5, pady=(10, 0))

        # 泵B控制 (类似泵A)
        pump_b_frame = ttk.LabelFrame(instruments_frame, text="泵B控制", padding="10")
        pump_b_frame.grid(row=0, column=1, sticky=(tk.W, tk.E), padx=(10, 0), pady=(0, 10))

        ttk.Label(pump_b_frame, text="流速 (mL/min):").grid(row=0, column=0, padx=(0, 5))
        self.pump_b_flow_var = tk.StringVar(value="0.0")
        self.pump_b_flow_entry = ttk.Entry(pump_b_frame, textvariable=self.pump_b_flow_var, width=10)
        self.pump_b_flow_entry.grid(row=0, column=1, padx=(0, 10))

        self.pump_b_set_flow_button = ttk.Button(pump_b_frame, text="设置流速",
                                                command=lambda: self.set_pump_flow('B'))
        self.pump_b_set_flow_button.grid(row=0, column=2, padx=(0, 10))

        self.pump_b_start_button = ttk.Button(pump_b_frame, text="启动",
                                             command=lambda: self.start_pump('B'))
        self.pump_b_start_button.grid(row=0, column=3, padx=(0, 5))

        self.pump_b_stop_button = ttk.Button(pump_b_frame, text="停止",
                                            command=lambda: self.stop_pump('B'))
        self.pump_b_stop_button.grid(row=0, column=4)

        self.pump_b_status_var = tk.StringVar(value="未运行")
        ttk.Label(pump_b_frame, text="状态:").grid(row=1, column=0, padx=(0, 5), pady=(10, 0))
        ttk.Label(pump_b_frame, textvariable=self.pump_b_status_var).grid(row=1, column=1, pady=(10, 0))

        self.pump_b_flow_display_var = tk.StringVar(value="0.0 mL/min")
        ttk.Label(pump_b_frame, text="当前流速:").grid(row=1, column=2, padx=(0, 5), pady=(10, 0))
        ttk.Label(pump_b_frame, textvariable=self.pump_b_flow_display_var).grid(row=1, column=3, pady=(10, 0))

        self.pump_b_pressure_var = tk.StringVar(value="0.0 MPa")
        ttk.Label(pump_b_frame, text="压力:").grid(row=1, column=4, padx=(0, 5), pady=(10, 0))
        ttk.Label(pump_b_frame, textvariable=self.pump_b_pressure_var).grid(row=1, column=5, pady=(10, 0))

        # 温度控制器
        temp_frame = ttk.LabelFrame(instruments_frame, text="温度控制", padding="10")
        temp_frame.grid(row=1, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(10, 10))

        ttk.Label(temp_frame, text="设定温度 (°C):").grid(row=0, column=0, padx=(0, 5))
        self.temp_set_var = tk.StringVar(value="25.0")
        self.temp_set_entry = ttk.Entry(temp_frame, textvariable=self.temp_set_var, width=10)
        self.temp_set_entry.grid(row=0, column=1, padx=(0, 10))

        self.temp_set_button = ttk.Button(temp_frame, text="设置温度",
                                         command=self.set_temperature)
        self.temp_set_button.grid(row=0, column=2, padx=(0, 20))

        self.temp_start_button = ttk.Button(temp_frame, text="启动加热",
                                           command=self.start_heating)
        self.temp_start_button.grid(row=0, column=3, padx=(0, 5))

        self.temp_stop_button = ttk.Button(temp_frame, text="停止加热",
                                          command=self.stop_heating)
        self.temp_stop_button.grid(row=0, column=4)

        # 温度状态显示
        self.temp_actual_var = tk.StringVar(value="--.- °C")
        ttk.Label(temp_frame, text="实际温度:").grid(row=1, column=0, padx=(0, 5), pady=(10, 0))
        ttk.Label(temp_frame, textvariable=self.temp_actual_var,
                 font=("Arial", 14)).grid(row=1, column=1, pady=(10, 0))

        self.temp_set_display_var = tk.StringVar(value="--.- °C")
        ttk.Label(temp_frame, text="设定温度:").grid(row=1, column=2, padx=(0, 5), pady=(10, 0))
        ttk.Label(temp_frame, textvariable=self.temp_set_display_var,
                 font=("Arial", 14)).grid(row=1, column=3, pady=(10, 0))

        self.temp_status_var = tk.StringVar(value="未运行")
        ttk.Label(temp_frame, text="状态:").grid(row=1, column=4, padx=(0, 5), pady=(10, 0))
        ttk.Label(temp_frame, textvariable=self.temp_status_var).grid(row=1, column=5, pady=(10, 0))

        # UV控制
        uv_frame = ttk.LabelFrame(instruments_frame, text="UV光谱仪控制", padding="10")
        uv_frame.grid(row=2, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(10, 0))

        # 灯控制
        self.uv_lamp_on_button = ttk.Button(uv_frame, text="开灯",
                                           command=self.turn_on_uv_lamp)
        self.uv_lamp_on_button.grid(row=0, column=0, padx=(0, 5))

        self.uv_lamp_off_button = ttk.Button(uv_frame, text="关灯",
                                            command=self.turn_off_uv_lamp)
        self.uv_lamp_off_button.grid(row=0, column=1, padx=(0, 10))

        # 波长控制
        ttk.Label(uv_frame, text="波长 (nm):").grid(row=0, column=2, padx=(0, 5))
        self.uv_wavelength_var = tk.StringVar(value="254")
        self.uv_wavelength_entry = ttk.Entry(uv_frame, textvariable=self.uv_wavelength_var, width=10)
        self.uv_wavelength_entry.grid(row=0, column=3, padx=(0, 10))

        self.uv_set_wavelength_button = ttk.Button(uv_frame, text="设置波长",
                                                 command=self.set_uv_wavelength)
        self.uv_set_wavelength_button.grid(row=0, column=4, padx=(0, 10))

        self.uv_init_button = ttk.Button(uv_frame, text="波长初始化",
                                        command=self.initialize_uv_wavelength)
        self.uv_init_button.grid(row=0, column=5, padx=(0, 5))

        self.uv_zero_button = ttk.Button(uv_frame, text="吸光度调零",
                                        command=self.zero_uv_absorbance)
        self.uv_zero_button.grid(row=0, column=6)

        # UV状态显示
        self.uv_lamp_status_var = tk.StringVar(value="关闭")
        ttk.Label(uv_frame, text="灯状态:").grid(row=1, column=0, padx=(0, 5), pady=(10, 0))
        ttk.Label(uv_frame, textvariable=self.uv_lamp_status_var).grid(row=1, column=1, pady=(10, 0))

        self.uv_absorbance_var = tk.StringVar(value="0.00000")
        ttk.Label(uv_frame, text="吸光度:").grid(row=1, column=2, padx=(0, 5), pady=(10, 0))
        ttk.Label(uv_frame, textvariable=self.uv_absorbance_var,
                 font=("Arial", 14)).grid(row=1, column=3, pady=(10, 0))

    def create_data_management_tab(self):
        """创建数据管理选项卡"""
        data_frame = ttk.Frame(self.notebook, padding="10")
        self.notebook.add(data_frame, text="数据管理")

        # CSV文件管理
        csv_frame = ttk.LabelFrame(data_frame, text="CSV文件管理", padding="10")
        csv_frame.grid(row=0, column=0, sticky=(tk.W, tk.E), pady=(0, 20))

        ttk.Label(csv_frame, text="当前CSV文件:").grid(row=0, column=0, padx=(0, 10))
        self.csv_path_var = tk.StringVar(value="未选择")
        ttk.Label(csv_frame, textvariable=self.csv_path_var).grid(row=0, column=1, padx=(0, 20))

        self.new_csv_button = ttk.Button(csv_frame, text="新建CSV",
                                        command=self.create_new_csv)
        self.new_csv_button.grid(row=0, column=2, padx=(0, 10))

        self.select_csv_button = ttk.Button(csv_frame, text="选择CSV",
                                           command=self.select_csv_file)
        self.select_csv_button.grid(row=0, column=3)

        # 手动数据记录
        record_frame = ttk.LabelFrame(data_frame, text="手动数据记录", padding="10")
        record_frame.grid(row=1, column=0, sticky=(tk.W, tk.E), pady=(20, 0))

        ttk.Label(record_frame, text="泵A流速:").grid(row=0, column=0, padx=(0, 5))
        self.record_flow_a_var = tk.StringVar(value="0.0")
        ttk.Label(record_frame, textvariable=self.record_flow_a_var).grid(row=0, column=1, padx=(0, 20))

        ttk.Label(record_frame, text="泵B流速:").grid(row=0, column=2, padx=(0, 5))
        self.record_flow_b_var = tk.StringVar(value="0.0")
        ttk.Label(record_frame, textvariable=self.record_flow_b_var).grid(row=0, column=3, padx=(0, 20))

        ttk.Label(record_frame, text="温度:").grid(row=0, column=4, padx=(0, 5))
        self.record_temp_var = tk.StringVar(value="0.0")
        ttk.Label(record_frame, textvariable=self.record_temp_var).grid(row=0, column=5)

        ttk.Label(record_frame, text="吸光度:").grid(row=1, column=0, padx=(0, 5), pady=(10, 0))
        self.record_absorbance_var = tk.StringVar(value="0.00000")
        ttk.Label(record_frame, textvariable=self.record_absorbance_var).grid(row=1, column=1, pady=(10, 0))

        self.record_data_button = ttk.Button(record_frame, text="记录当前数据",
                                            command=self.record_current_data)
        self.record_data_button.grid(row=1, column=2, padx=(20, 0), pady=(10, 0))

        # 数据预览
        preview_frame = ttk.LabelFrame(data_frame, text="数据预览", padding="10")
        preview_frame.grid(row=2, column=0, sticky=(tk.W, tk.E, tk.N, tk.S), pady=(20, 0))

        self.data_preview_text = tk.Text(preview_frame, height=15, width=80)
        scrollbar = ttk.Scrollbar(preview_frame, orient=tk.VERTICAL, command=self.data_preview_text.yview)
        self.data_preview_text.configure(yscrollcommand=scrollbar.set)

        self.data_preview_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        scrollbar.grid(row=0, column=1, sticky=(tk.N, tk.S))

        # 配置网格权重
        data_frame.columnconfigure(0, weight=1)
        data_frame.rowconfigure(2, weight=1)
        preview_frame.columnconfigure(0, weight=1)
        preview_frame.rowconfigure(0, weight=1)

    def create_bayesian_optimization_tab(self):
        """创建贝叶斯优化选项卡"""
        opt_frame = ttk.Frame(self.notebook, padding="10")
        self.notebook.add(opt_frame, text="贝叶斯优化")

        # 系统状态
        status_frame = ttk.LabelFrame(opt_frame, text="系统状态", padding="10")
        status_frame.grid(row=0, column=0, sticky=(tk.W, tk.E), pady=(0, 20))

        self.system_status_var = tk.StringVar(value="未就绪")
        ttk.Label(status_frame, text="当前状态:").grid(row=0, column=0, padx=(0, 10))
        ttk.Label(status_frame, textvariable=self.system_status_var,
                font=("Arial", 14, "bold")).grid(row=0, column=1)

        self.update_system_status()

        # 手动优化
        manual_frame = ttk.LabelFrame(opt_frame, text="手动贝叶斯优化", padding="10")
        manual_frame.grid(row=1, column=0, sticky=(tk.W, tk.E), pady=(0, 20))

        ttk.Label(manual_frame, text="优化模式:").grid(row=0, column=0, padx=(0, 10))
        self.manual_mode_var = tk.StringVar(value="absolute_absorbance")
        # 修改：添加 conversion_efficiency 选项
        mode_combo = ttk.Combobox(manual_frame, textvariable=self.manual_mode_var,
                                 values=["absolute_absorbance", "reaction_efficiency", "conversion_efficiency"], width=25)
        mode_combo.grid(row=0, column=1, padx=(0, 20))

        self.manual_optimize_button = ttk.Button(manual_frame, text="优化",
                                                command=self.manual_optimize)
        self.manual_optimize_button.grid(row=0, column=2, padx=(0, 20))

        self.manual_execute_button = ttk.Button(manual_frame, text="执行推荐条件",
                                               command=self.manual_execute, state=tk.DISABLED)
        self.manual_execute_button.grid(row=0, column=3, padx=(0, 20))

        self.manual_record_button = ttk.Button(manual_frame, text="记录数据",
                                              command=self.manual_record, state=tk.DISABLED)
        self.manual_record_button.grid(row=0, column=4)

        # 推荐条件显示
        self.manual_recommendation_text = tk.Text(manual_frame, height=6, width=60)
        self.manual_recommendation_text.grid(row=1, column=0, columnspan=5, pady=(10, 0), sticky=(tk.W, tk.E))

        # 自动优化
        auto_frame = ttk.LabelFrame(opt_frame, text="自动贝叶斯优化", padding="10")
        auto_frame.grid(row=2, column=0, sticky=(tk.W, tk.E), pady=(0, 20))

        ttk.Label(auto_frame, text="优化模式:").grid(row=0, column=0, padx=(0, 10))
        self.auto_mode_var = tk.StringVar(value="absolute_absorbance")
        # 修改：添加 conversion_efficiency 选项
        auto_mode_combo = ttk.Combobox(auto_frame, textvariable=self.auto_mode_var,
                                      values=["absolute_absorbance", "reaction_efficiency", "conversion_efficiency"], width=25)
        auto_mode_combo.grid(row=0, column=1, padx=(0, 20))

        ttk.Label(auto_frame, text="保留时间 (秒):").grid(row=0, column=2, padx=(0, 10))
        self.residence_time_var = tk.StringVar(value="1.0")
        self.residence_time_entry = ttk.Entry(auto_frame, textvariable=self.residence_time_var, width=10)
        self.residence_time_entry.grid(row=0, column=3, padx=(0, 20))

        self.auto_start_button = ttk.Button(auto_frame, text="开始自动优化",
                                           command=self.start_auto_optimization)
        self.auto_start_button.grid(row=0, column=4, padx=(0, 10))

        self.auto_stop_button = ttk.Button(auto_frame, text="停止优化",
                                          command=self.stop_auto_optimization, state=tk.DISABLED)
        self.auto_stop_button.grid(row=0, column=5)

        # 自动优化状态
        self.auto_status_text = tk.Text(auto_frame, height=8, width=80)
        self.auto_status_text.grid(row=1, column=0, columnspan=6, pady=(10, 0), sticky=(tk.W, tk.E))

        # 配置网格权重
        opt_frame.columnconfigure(0, weight=1)

    # ========== 仪器控制方法 ==========

    def set_pump_flow(self, pump_id):
        """设置泵流速"""
        try:
            if pump_id == 'A':
                flow_rate = float(self.pump_a_flow_var.get())
                if self.pump_a.set_flow_rate(flow_rate):
                    messagebox.showinfo("成功", f"泵A流速已设置为 {flow_rate} mL/min")
                else:
                    messagebox.showerror("错误", "设置泵A流速失败")
            else:
                flow_rate = float(self.pump_b_flow_var.get())
                if self.pump_b.set_flow_rate(flow_rate):
                    messagebox.showinfo("成功", f"泵B流速已设置为 {flow_rate} mL/min")
                else:
                    messagebox.showerror("错误", "设置泵B流速失败")
        except ValueError:
            messagebox.showerror("错误", "请输入有效的流速值")

    def start_pump(self, pump_id):
        """启动泵"""
        if pump_id == 'A':
            if self.pump_a.start_pump():
                self.pump_a_status_var.set("运行中")
                self.pump_a_running = True
                messagebox.showinfo("成功", "泵A已启动")
            else:
                messagebox.showerror("错误", "启动泵A失败")
        else:
            if self.pump_b.start_pump():
                self.pump_b_status_var.set("运行中")
                self.pump_b_running = True
                messagebox.showinfo("成功", "泵B已启动")
            else:
                messagebox.showerror("错误", "启动泵B失败")

    def stop_pump(self, pump_id):
        """停止泵"""
        if pump_id == 'A':
            if self.pump_a.stop_pump():
                self.pump_a_status_var.set("已停止")
                self.pump_a_running = False
                messagebox.showinfo("成功", "泵A已停止")
            else:
                messagebox.showerror("错误", "停止泵A失败")
        else:
            if self.pump_b.stop_pump():
                self.pump_b_status_var.set("已停止")
                self.pump_b_running = False
                messagebox.showinfo("成功", "泵B已停止")
            else:
                messagebox.showerror("错误", "停止泵B失败")

    def set_temperature(self):
        """设置温度"""
        try:
            temp = float(self.temp_set_var.get())
            if self.temp_controller.set_temperature(temp):
                messagebox.showinfo("成功", f"温度已设置为 {temp} °C")
            else:
                messagebox.showerror("错误", "设置温度失败")
        except ValueError:
            messagebox.showerror("错误", "请输入有效的温度值")

    def start_heating(self):
        """启动加热"""
        if self.temp_controller.start_heating():
            self.temp_status_var.set("运行中")
            self.temp_running = True
            messagebox.showinfo("成功", "加热已启动")
        else:
            messagebox.showerror("错误", "启动加热失败")

    def stop_heating(self):
        """停止加热"""
        if self.temp_controller.stop_heating():
            self.temp_status_var.set("已停止")
            self.temp_running = False
            messagebox.showinfo("成功", "加热已停止")
        else:
            messagebox.showerror("错误", "停止加热失败")

    def turn_on_uv_lamp(self):
        """开启UV灯"""
        if self.uv_controller.turn_on_lamp():
            self.uv_lamp_status_var.set("开启")
            self.uv_lamp_on = True
            messagebox.showinfo("成功", "UV灯已开启")
        else:
            messagebox.showerror("错误", "开启UV灯失败")

    def turn_off_uv_lamp(self):
        """关闭UV灯"""
        if self.uv_controller.turn_off_lamp():
            self.uv_lamp_status_var.set("关闭")
            self.uv_lamp_on = False
            messagebox.showinfo("成功", "UV灯已关闭")
        else:
            messagebox.showerror("错误", "关闭UV灯失败")

    def set_uv_wavelength(self):
        """设置UV波长"""
        try:
            wavelength = int(self.uv_wavelength_var.get())
            if self.uv_controller.set_wavelength1(wavelength):
                messagebox.showinfo("成功", f"UV波长已设置为 {wavelength} nm")
            else:
                messagebox.showerror("错误", "设置UV波长失败")
        except ValueError:
            messagebox.showerror("错误", "请输入有效的波长值")

    def initialize_uv_wavelength(self):
        """初始化UV波长"""
        if self.uv_controller.initialize_wavelength():
            messagebox.showinfo("成功", "UV波长已初始化")
        else:
            messagebox.showerror("错误", "UV波长初始化失败")

    def zero_uv_absorbance(self):
        """调零UV吸光度"""
        if self.uv_controller.zero_absorbance():
            messagebox.showinfo("成功", "UV吸光度已调零")
        else:
            messagebox.showerror("错误", "UV吸光度调零失败")

    # ========== 数据管理方法 ==========

    def create_new_csv(self):
        """新建CSV文件"""
        file_path = filedialog.asksaveasfilename(
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")]
        )
        if file_path:
            try:
                # 创建空的DataFrame
                df = pd.DataFrame(columns=['flow1', 'flow2', 'temperature', 'absorbance'])
                df.to_csv(file_path, index=False)
                self.current_csv_path = file_path
                self.csv_path_var.set(os.path.basename(file_path))
                self.update_data_preview()
                messagebox.showinfo("成功", f"CSV文件已创建: {file_path}")
            except Exception as e:
                messagebox.showerror("错误", f"创建CSV文件失败: {str(e)}")

    def select_csv_file(self):
        """选择CSV文件"""
        file_path = filedialog.askopenfilename(
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")]
        )
        if file_path:
            try:
                # 验证CSV文件格式
                df = pd.read_csv(file_path)
                required_columns = ['flow1', 'flow2', 'temperature', 'absorbance']
                if not all(col in df.columns for col in required_columns):
                    messagebox.showerror("错误", "CSV文件必须包含列: flow1, flow2, temperature, absorbance")
                    return

                self.current_csv_path = file_path
                self.csv_path_var.set(os.path.basename(file_path))
                self.update_data_preview()
                messagebox.showinfo("成功", f"CSV文件已选择: {file_path}")
            except Exception as e:
                messagebox.showerror("错误", f"选择CSV文件失败: {str(e)}")

    def record_current_data(self):
        """记录当前数据"""
        if not self.current_csv_path:
            messagebox.showerror("错误", "请先选择或创建CSV文件")
            return

        try:
            # 从缓存的StringVar中获取当前读数（由后台线程持续更新）
            # 这样避免了多次查询设备导致响应延迟或丢失
            flow_a = float(self.record_flow_a_var.get() or '0')
            flow_b = float(self.record_flow_b_var.get() or '0')
            temp = float(self.record_temp_var.get() or '0')
            absorbance = float(self.record_absorbance_var.get() or '0')

            # 创建新数据行
            new_data = pd.DataFrame({
                'flow1': [flow_a],
                'flow2': [flow_b],
                'temperature': [temp],
                'absorbance': [absorbance]
            })

            # 读取现有数据并追加
            if os.path.exists(self.current_csv_path):
                existing_data = pd.read_csv(self.current_csv_path)
                updated_data = pd.concat([existing_data, new_data], ignore_index=True)
            else:
                updated_data = new_data

            # 保存到CSV
            updated_data.to_csv(self.current_csv_path, index=False)

            # 更新预览
            self.update_data_preview()

            messagebox.showinfo("成功", "数据已记录到CSV文件")

        except Exception as e:
            messagebox.showerror("错误", f"记录数据失败: {str(e)}")

    def update_data_preview(self):
        """更新数据预览"""
        if not self.current_csv_path or not os.path.exists(self.current_csv_path):
            self.data_preview_text.delete(1.0, tk.END)
            return

        try:
            df = pd.read_csv(self.current_csv_path)
            self.data_preview_text.delete(1.0, tk.END)
            self.data_preview_text.insert(tk.END, df.to_string(index=False))
        except Exception as e:
            self.data_preview_text.delete(1.0, tk.END)
            self.data_preview_text.insert(tk.END, f"读取数据失败: {str(e)}")

    # ========== 贝叶斯优化方法 ==========

    def update_system_status(self):
        """更新系统状态"""
        """
        if self.uv_controller is None or self.pump_a is None or self.pump_b is None or self.temp_controller is None:
            self.system_status_var.set("设备未连接")
            self.system_ready = False
            return
        """

        try:
            # 使用缓存的状态变量，不再向仪器发送指令
            uv_ready = self.uv_lamp_on or self.uv_lamp_status_cache
            pump_a_ready = self.pump_a_running or self.pump_a_status_cache
            pump_b_ready = self.pump_b_running or self.pump_b_status_cache
            temp_ready = self.temp_running or self.temp_status_cache

            # 这里可按实际需求决定是否强制温度运行
            is_ready = uv_ready and pump_a_ready and pump_b_ready # and temp_ready

            self.system_ready = is_ready
            self.system_status_var.set("就绪" if is_ready else "未就绪")
            # print(f"update_system_status: uv={uv_ready}, pump_a={pump_a_ready}, pump_b={pump_b_ready}, temp={temp_ready}, system_ready={is_ready}")

        except Exception as e:
            self.system_status_var.set("状态检查失败")
            self.system_ready = False
            print(f"状态检查错误: {e}")
        '''
        try:
            # 检查所有设备状态
            uv_lamp_on = self.uv_controller.read_lamp_status()
            pump_a_running = self.pump_a.read_pump_status()
            pump_b_running = self.pump_b.read_pump_status()
            temp_running = self.temp_controller.read_status()

            if uv_lamp_on and pump_a_running and pump_b_running and temp_running:
                self.system_status_var.set("就绪")
                self.manual_optimize_button.config(state=tk.NORMAL)
                self.auto_start_button.config(state=tk.NORMAL)
            else:
                self.system_status_var.set("未就绪")
                self.manual_optimize_button.config(state=tk.DISABLED)
                self.auto_start_button.config(state=tk.DISABLED)

        except Exception as e:
            self.system_status_var.set("状态检查失败")
            print(f"状态检查错误: {e}")

        '''

    def manual_optimize(self):
        """手动优化"""
        if not self.system_ready:
            messagebox.showerror("错误", "系统未就绪，请检查设备连接")
            return

        if not self.current_csv_path:
            messagebox.showerror("错误", "请先选择CSV文件")
            return

        try:
            mode = self.manual_mode_var.get()

            # 调用优化API
            result = self.optimizer_api.optimize(
                csv_path=self.current_csv_path,
                mode=mode,
                acquisition_function='ei'
            )

            if result['status'] == 'success':
                recommendation = result['recommendation']
            
                # 根据模式显示不同的预期值标签
                if mode == "absolute_absorbance":
                    expected_label = "预期吸光度"
                elif mode == "reaction_efficiency":
                    expected_label = "预期效率值"
                elif mode == "conversion_efficiency":
                    expected_label = "预期转化效率"
                else:
                    expected_label = "预期值"
            
                self.manual_recommendation_text.delete(1.0, tk.END)
                self.manual_recommendation_text.insert(tk.END,
                    f"推荐条件:\n"
                    f"泵A流速: {recommendation['flow1']:.3f} mL/min\n"
                    f"泵B流速: {recommendation['flow2']:.3f} mL/min\n"
                    f"温度: {recommendation['temperature']:.1f} °C\n"
                    f"{expected_label}: {recommendation['expected_value']:.4f}\n"
                    f"不确定性: {recommendation['uncertainty']:.4f}"
                )

                # 存储推荐条件
                self.manual_recommendation = recommendation

                # 启用执行按钮
                self.manual_execute_button.config(state=tk.NORMAL)
                self.manual_record_button.config(state=tk.DISABLED)

                messagebox.showinfo("优化完成", "已生成推荐条件，请点击'执行'按钮应用条件")
            else:
                messagebox.showerror("优化失败", result.get('message', '未知错误'))

        except Exception as e:
            messagebox.showerror("错误", f"优化过程出错: {str(e)}")

    def manual_execute(self):
        """执行推荐条件"""
        if not hasattr(self, 'manual_recommendation'):
            return

        try:
            rec = self.manual_recommendation

            # 设置泵流速
            self.pump_a.set_flow_rate(rec['flow1'])
            time.sleep(0.5)  # 等待设备响应
            self.pump_b.set_flow_rate(rec['flow2'])
            time.sleep(0.5)  # 等待设备响应

            # 设置温度
            self.temp_controller.set_temperature(rec['temperature'])
            time.sleep(0.5)  # 等待设备响应

            # 更新显示
            self.pump_a_flow_var.set(f"{rec['flow1']:.3f}")
            self.pump_b_flow_var.set(f"{rec['flow2']:.3f}")
            self.temp_set_var.set(f"{rec['temperature']:.1f}")

            # 启用记录按钮
            self.manual_record_button.config(state=tk.NORMAL)
            self.manual_execute_button.config(state=tk.DISABLED)

            messagebox.showinfo("执行完成", "推荐条件已应用，请等待反应体系稳定后记录数据")

        except Exception as e:
            messagebox.showerror("错误", f"执行推荐条件失败: {str(e)}")

    def manual_record(self):
        """手动记录数据"""
        self.record_current_data()
        self.manual_record_button.config(state=tk.DISABLED)
        messagebox.showinfo("记录完成", "数据已记录，可以进行下一次优化")

    def start_auto_optimization(self):
        """开始自动优化"""
        if not self.system_ready:
            messagebox.showerror("错误", "系统未就绪，请检查设备连接")
            return

        if not self.current_csv_path:
            messagebox.showerror("错误", "请先选择CSV文件")
            return

        try:
            self.residence_time = float(self.residence_time_var.get())
            if self.residence_time <= 0:
                raise ValueError("保留时间必须大于0")

            self.auto_optimization_running = True
            self.auto_thread = threading.Thread(target=self.auto_optimization_loop, daemon=True)
            self.auto_thread.start()

            self.auto_start_button.config(state=tk.DISABLED)
            self.auto_stop_button.config(state=tk.NORMAL)

            self.auto_status_text.delete(1.0, tk.END)
            self.auto_status_text.insert(tk.END, f"自动优化已启动\n保留时间: {self.residence_time} 秒\n")

        except ValueError as e:
            messagebox.showerror("错误", f"参数错误: {str(e)}")

    def stop_auto_optimization(self):
        """停止自动优化"""
        self.auto_optimization_running = False
        if self.auto_thread and self.auto_thread.is_alive():
            self.auto_thread.join(timeout=2)

        self.auto_start_button.config(state=tk.NORMAL)
        self.auto_stop_button.config(state=tk.DISABLED)

        self.auto_status_text.insert(tk.END, "自动优化已停止\n")

    def auto_optimization_loop(self):
        """自动优化循环"""
        mode = self.auto_mode_var.get()
    
        # 根据模式显示不同的目标标签
        if mode == "absolute_absorbance":
            target_label = "吸光度"
        elif mode == "reaction_efficiency":
            target_label = "效率值"
        elif mode == "conversion_efficiency":
            target_label = "转化效率"
        else:
            target_label = "目标值"

        while self.auto_optimization_running:
            try:
                # 检查系统状态
                self.update_system_status()
                if self.system_status_var.get() != "就绪":
                    self.auto_status_text.insert(tk.END, "系统未就绪，等待...\n")
                    time.sleep(1)
                    continue

                # 执行优化
                self.auto_status_text.insert(tk.END, "正在优化...\n")
                result = self.optimizer_api.optimize(
                    csv_path=self.current_csv_path,
                    mode=mode,
                    acquisition_function='ei'
                )

                if result['status'] != 'success':
                    self.auto_status_text.insert(tk.END, f"优化失败: {result.get('message', '未知错误')}\n")
                    time.sleep(5)
                    continue

                recommendation = result['recommendation']
                self.auto_status_text.insert(tk.END,
                    f"推荐条件: 泵A={recommendation['flow1']:.3f}, 泵B={recommendation['flow2']:.3f}, 温度={recommendation['temperature']:.1f}\n"
                    f"预期{target_label}: {recommendation['expected_value']:.4f}\n"
                )

                # 应用条件
                self.pump_a.set_flow_rate(recommendation['flow1'])
                time.sleep(0.5)  # 等待设备响应
                self.pump_b.set_flow_rate(recommendation['flow2'])
                time.sleep(0.5)  # 等待设备响应
                self.temp_controller.set_temperature(recommendation['temperature'])

                self.auto_status_text.insert(tk.END, "等待3秒...\n")
                time.sleep(3)

                # 等待保留时间
                wait_time = 4 * self.residence_time
                self.auto_status_text.insert(tk.END, f"等待 {wait_time:.1f} 秒...\n")
                time.sleep(wait_time)

                # 记录数据
                self.record_current_data()
                self.update_data_preview()

                self.auto_status_text.insert(tk.END, "数据已记录\n\n")

            except Exception as e:
                self.auto_status_text.insert(tk.END, f"循环出错: {str(e)}\n")
                time.sleep(5)

    # ========== 状态更新方法 ==========

    def start_status_updates(self):
        """启动状态更新线程"""
        # 泵状态更新 (每1.13秒)
        self.update_running['pump'] = True
        self.update_threads['pump'] = threading.Thread(target=self.update_pump_status, daemon=True)
        self.update_threads['pump'].start()

        # 温度状态更新 (每1.37秒)
        self.update_running['temp'] = True
        self.update_threads['temp'] = threading.Thread(target=self.update_temp_status, daemon=True)
        self.update_threads['temp'].start()

        # UV状态更新 (每1.49秒)
        self.update_running['uv'] = True
        self.update_threads['uv'] = threading.Thread(target=self.update_uv_status, daemon=True)
        self.update_threads['uv'].start()

        # 系统状态更新 (每1秒)
        self.update_running['system'] = True
        self.update_threads['system'] = threading.Thread(target=self.update_system_status_loop, daemon=True)
        self.update_threads['system'].start()

        # print(f"update_status started: {self.update_running}")

    def update_pump_status(self):
        """更新泵状态"""
        while self.update_running.get('pump', False):
            try:
                # 泵A
                flow_a = self.pump_a.read_current_flow()
                pressure_a = self.pump_a.read_pressure()
                status_a = self.pump_a.read_pump_status()

                # 只在响应非空时更新缓存，防止设备无响应导致数据丢失
                if flow_a is not None:
                    self.pump_a_flow_cache = flow_a
                    self.pump_a_flow_display_var.set(f"{self.pump_a_flow_cache:.3f} mL/min")
                    self.record_flow_a_var.set(f"{self.pump_a_flow_cache:.3f}")
                else:
                    # 响应为空，使用缓存数据更新显示
                    self.pump_a_flow_display_var.set(f"{self.pump_a_flow_cache:.3f} mL/min")
                    self.record_flow_a_var.set(f"{self.pump_a_flow_cache:.3f}")

                if pressure_a is not None:
                    self.pump_a_pressure_cache = pressure_a
                    self.pump_a_pressure_var.set(f"{self.pump_a_pressure_cache:.3f} MPa")
                else:
                    # 响应为空，使用缓存数据更新显示
                    self.pump_a_pressure_var.set(f"{self.pump_a_pressure_cache:.3f} MPa")

                if status_a is not None:
                    self.pump_a_status_cache = status_a
                    self.pump_a_running = bool(self.pump_a_status_cache)
                    self.pump_a_status_var.set("运行中" if self.pump_a_status_cache else "已停止")
                else:
                    # 响应为空，使用缓存数据更新显示
                    self.pump_a_status_var.set("运行中" if self.pump_a_status_cache else "已停止")

                # 泵B
                flow_b = self.pump_b.read_current_flow()
                pressure_b = self.pump_b.read_pressure()
                status_b = self.pump_b.read_pump_status()

                # 只在响应非空时更新缓存
                if flow_b is not None:
                    self.pump_b_flow_cache = flow_b
                    self.pump_b_flow_display_var.set(f"{self.pump_b_flow_cache:.3f} mL/min")
                    self.record_flow_b_var.set(f"{self.pump_b_flow_cache:.3f}")
                else:
                    # 响应为空，使用缓存数据更新显示
                    self.pump_b_flow_display_var.set(f"{self.pump_b_flow_cache:.3f} mL/min")
                    self.record_flow_b_var.set(f"{self.pump_b_flow_cache:.3f}")

                if pressure_b is not None:
                    self.pump_b_pressure_cache = pressure_b
                    self.pump_b_pressure_var.set(f"{self.pump_b_pressure_cache:.3f} MPa")
                else:
                    # 响应为空，使用缓存数据更新显示
                    self.pump_b_pressure_var.set(f"{self.pump_b_pressure_cache:.3f} MPa")

                if status_b is not None:
                    self.pump_b_status_cache = status_b
                    self.pump_b_running = bool(self.pump_b_status_cache)
                    self.pump_b_status_var.set("运行中" if self.pump_b_status_cache else "已停止")
                else:
                    # 响应为空，使用缓存数据更新显示
                    self.pump_b_status_var.set("运行中" if self.pump_b_status_cache else "已停止")

                # print(f"泵状态更新: 泵A流速={self.pump_a_flow_cache}, 压力={self.pump_a_pressure_cache}, 状态={'运行中' if self.pump_a_status_cache else '已停止'}; "
                      # f"泵B流速={self.pump_b_flow_cache}, 压力={self.pump_b_pressure_cache}, 状态={'运行中' if self.pump_b_status_cache else '已停止'}")

            except Exception as e:
                print(f"泵状态更新错误: {e}")

            time.sleep(1.13)

    def update_temp_status(self):
        """更新温度状态"""
        while self.update_running.get('temp', False):
            try:
                actual_temp = self.temp_controller.read_actual_temperature()
                set_temp = self.temp_controller.read_set_temperature()
                temp_status = self.temp_controller.read_status()

                # 只在响应非空时更新缓存
                if actual_temp is not None:
                    self.temp_actual_cache = actual_temp
                    self.temp_actual_var.set(f"{self.temp_actual_cache:.1f} °C")
                    self.record_temp_var.set(f"{self.temp_actual_cache:.1f}")
                else:
                    # 响应为空，使用缓存数据更新显示
                    self.temp_actual_var.set(f"{self.temp_actual_cache:.1f} °C")
                    self.record_temp_var.set(f"{self.temp_actual_cache:.1f}")

                if set_temp is not None:
                    self.temp_set_cache = set_temp
                    self.temp_set_display_var.set(f"{self.temp_set_cache:.1f} °C")
                else:
                    # 响应为空，使用缓存数据更新显示
                    self.temp_set_display_var.set(f"{self.temp_set_cache:.1f} °C")

                # 温度状态通过read_status判断
                if temp_status is not None:
                    self.temp_status_cache = temp_status
                    self.temp_running = bool(self.temp_status_cache)
                    self.temp_status_var.set("运行中" if self.temp_status_cache else "已停止")
                else:
                    # 响应为空，使用缓存数据更新显示
                    self.temp_status_var.set("运行中" if self.temp_status_cache else "已停止")
                
                # print(f"温度状态更新: 实际温度={self.temp_actual_cache}, 设定温度={self.temp_set_cache}, 状态={'运行中' if self.temp_status_cache else '已停止'}")

            except Exception as e:
                print(f"温度状态更新错误: {e}")

            time.sleep(1.37)

    def update_uv_status(self):
        """更新UV状态"""
        while self.update_running.get('uv', False):
            try:
                lamp_status = self.uv_controller.read_lamp_status()
                absorbance = self.uv_controller.read_absorbance1()

                # 只在响应非空时更新缓存
                if lamp_status is not None:
                    self.uv_lamp_status_cache = lamp_status
                    self.uv_lamp_on = bool(self.uv_lamp_status_cache)
                    self.uv_lamp_status_var.set("开启" if self.uv_lamp_status_cache else "关闭")
                else:
                    # 响应为空，使用缓存数据更新显示
                    self.uv_lamp_status_var.set("开启" if self.uv_lamp_status_cache else "关闭")

                if absorbance is not None:
                    self.uv_absorbance_cache = absorbance
                    self.uv_absorbance_var.set(f"{self.uv_absorbance_cache:.5f}")
                    self.record_absorbance_var.set(f"{self.uv_absorbance_cache:.5f}")
                else:
                    # 响应为空，使用缓存数据更新显示
                    self.uv_absorbance_var.set(f"{self.uv_absorbance_cache:.5f}")
                    self.record_absorbance_var.set(f"{self.uv_absorbance_cache:.5f}")
                    
                # print(f"UV状态更新: 灯状态={'开启' if self.uv_lamp_status_cache else '关闭'}, 吸光度={self.uv_absorbance_cache}")

            except Exception as e:
                print(f"UV状态更新错误: {e}")

            time.sleep(1.49)

    def update_system_status_loop(self):
        """系统状态更新循环"""
        # print("update_system_status_loop started")
        while self.update_running.get('system', False):
            # print(f"update_system_status_loop: update_running = {self.update_running}")
            self.update_system_status()
            # print("update_system_status_loop tick")
            time.sleep(5)
        print("update_system_status_loop stopped")

def main():
    """主函数"""
    root = tk.Tk()
    app = FlowReactionOptimizerGUI(root)
    root.mainloop()

if __name__ == "__main__":
    main()

