import tkinter as tk
from tkinter import ttk, messagebox
import serial
import serial.tools.list_ports
import threading
import time
from datetime import datetime

class ModbusRTU:
    """Modbus RTU通信类"""
    
    @staticmethod
    def crc16(data):
        """计算Modbus RTU CRC16校验码"""
        crc = 0xFFFF
        for pos in data:
            crc ^= pos
            for _ in range(8):
                if (crc & 1) != 0:
                    crc >>= 1
                    crc ^= 0xA001
                else:
                    crc >>= 1
        return crc
    
    @staticmethod
    def create_read_holding_registers(slave_id, reg_addr, reg_count):
        """创建读取保持寄存器指令"""
        data = bytes([slave_id, 0x03, reg_addr >> 8, reg_addr & 0xFF, 
                      reg_count >> 8, reg_count & 0xFF])
        crc = ModbusRTU.crc16(data)
        return data + bytes([crc & 0xFF, crc >> 8])
    
    @staticmethod
    def create_write_single_register(slave_id, reg_addr, value):
        """创建写入单个寄存器指令"""
        data = bytes([slave_id, 0x06, reg_addr >> 8, reg_addr & 0xFF, 
                      value >> 8, value & 0xFF])
        crc = ModbusRTU.crc16(data)
        return data + bytes([crc & 0xFF, crc >> 8])
    
    @staticmethod
    def parse_read_holding_registers(response):
        """解析读取保持寄存器响应"""
        if len(response) < 5:
            return None
        
        slave_id = response[0]
        func_code = response[1]
        byte_count = response[2]
        
        if func_code != 0x03 or byte_count % 2 != 0:
            return None
        
        values = []
        for i in range(0, byte_count, 2):
            value = (response[3 + i] << 8) + response[4 + i]
            values.append(value)
        
        return values

class TemperatureController:
    """恒温加热器控制类"""
    
    def __init__(self, port, baudrate=9600, timeout=1):
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.serial = None
        self.slave_id = 0x01  # 默认从机地址
        self.connected = False
        self.running = False
        self.actual_temp = 0.0
        self.set_temp = 0.0
        self.ramp_rate = 0.0
        self.max_temp = 80.0  # 默认最高温度限制
        self.safety_temp = 140.0  # 安全温度上限
        
    def connect(self):
        """连接恒温加热器"""
        try:
            self.serial = serial.Serial(
                port=self.port,
                baudrate=self.baudrate,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_EVEN,
                stopbits=serial.STOPBITS_ONE,
                timeout=self.timeout
            )
            self.connected = True
            return True
        except Exception as e:
            print(f"恒温加热器连接失败: {e}")
            return False
    
    def disconnect(self):
        """断开连接"""
        if self.serial and self.serial.is_open:
            self.serial.close()
        self.connected = False
    
    def send_command(self, command):
        """发送指令并接收响应"""
        if not self.connected or not self.serial:
            return None
        
        try:
            self.serial.write(command)
            time.sleep(0.05)  # 等待响应
            
            # 读取响应
            response = self.serial.read(256)
            return response
        except Exception as e:
            print(f"恒温加热器通信错误: {e}")
            return None
    
    # ========== 恒温加热器控制函数 ==========
    
    def read_actual_temperature(self):
        """读取实际温度 (°C)"""
        command = ModbusRTU.create_read_holding_registers(self.slave_id, 0x2000, 1)
        response = self.send_command(command)
        
        if response:
            values = ModbusRTU.parse_read_holding_registers(response)
            if values and len(values) > 0:
                self.actual_temp = float(values[0])  # 转换为°C
                return self.actual_temp
        
        return None
    
    def read_set_temperature(self):
        """读取设定温度 (°C)"""
        command = ModbusRTU.create_read_holding_registers(self.slave_id, 0x2601, 1)
        response = self.send_command(command)
        
        if response:
            values = ModbusRTU.parse_read_holding_registers(response)
            if values and len(values) > 0:
                self.set_temp = float(values[0])  # 转换为°C
                return self.set_temp
        
        return None
    
    def set_temperature(self, temperature):
        """设置恒温温度 (°C)"""
        if temperature < 1 or temperature > self.safety_temp:
            return False
        
        temp_int = int(temperature)
        command = ModbusRTU.create_write_single_register(self.slave_id, 0x2103, temp_int)
        response = self.send_command(command)
        
        if response and len(response) >= 8:
            self.set_temp = temperature
            return True
        
        return False
    
    def read_ramp_rate(self):
        """读取温度爬坡速率 (°C/s)"""
        command = ModbusRTU.create_read_holding_registers(self.slave_id, 0x270D, 1)
        response = self.send_command(command)
        
        if response:
            values = ModbusRTU.parse_read_holding_registers(response)
            if values and len(values) > 0:
                self.ramp_rate = values[0] / 10.0  # 转换为°C/s
                return self.ramp_rate
        
        return None
    
    def set_ramp_rate(self, rate):
        """设置温度爬坡速率 (°C/s)"""
        if rate < 0:
            return False
        
        rate_int = int(rate * 10)  # 乘以10转换为整数
        command = ModbusRTU.create_write_single_register(self.slave_id, 0x270D, rate_int)
        response = self.send_command(command)
        
        if response and len(response) >= 8:
            self.ramp_rate = rate
            return True
        
        return False
    
    def start_heating(self):
        """启动恒温加热"""
        # 启动指令: 01 06 00 00 01 00 88 5A
        command = bytes([self.slave_id, 0x06, 0x00, 0x00, 0x01, 0x00])
        crc = ModbusRTU.crc16(command)
        command = command + bytes([crc & 0xFF, crc >> 8])
        
        response = self.send_command(command)
        
        if response and len(response) >= 8:
            self.running = True
            return True
        
        return False
    
    def stop_heating(self):
        """停止恒温加热"""
        # 停止指令: 01 06 00 00 01 01 49 9A
        command = bytes([self.slave_id, 0x06, 0x00, 0x00, 0x01, 0x01])
        crc = ModbusRTU.crc16(command)
        command = command + bytes([crc & 0xFF, crc >> 8])
        
        response = self.send_command(command)
        
        if response and len(response) >= 8:
            self.running = False
            return True
        
        return False
    
    def read_status(self):
        """读取运行状态（通过读取设定温度判断）"""
        # 通过读取设定温度来间接判断设备是否响应
        temp = self.read_set_temperature()
        return temp is not None

class TemperatureControllerGUI:
    """恒温加热器GUI界面"""
    
    def __init__(self, root):
        self.root = root
        self.root.title("Modbus RTU 恒温加热器控制程序")
        self.root.geometry("800x700")
        
        self.controller = None
        self.update_thread = None
        self.running = False
        
        # 创建GUI组件
        self.create_widgets()
        
        # 扫描可用串口
        self.scan_ports()
        
    def create_widgets(self):
        """创建GUI组件"""
        # 主框架
        main_frame = ttk.Frame(self.root, padding="10")
        main_frame.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 标题
        title_label = ttk.Label(main_frame, text="恒温加热器控制系统", 
                                font=("Arial", 18, "bold"))
        title_label.grid(row=0, column=0, columnspan=2, pady=(0, 20))
        
        # 连接设置区域
        connection_frame = ttk.LabelFrame(main_frame, text="连接设置", padding="10")
        connection_frame.grid(row=1, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(0, 20))
        
        ttk.Label(connection_frame, text="串口选择:").grid(row=0, column=0, padx=(0, 5))
        
        self.port_var = tk.StringVar()
        self.port_combo = ttk.Combobox(connection_frame, textvariable=self.port_var, width=15)
        self.port_combo.grid(row=0, column=1, padx=(0, 10))
        
        self.connect_button = ttk.Button(connection_frame, text="连接", 
                                        command=self.toggle_connection)
        self.connect_button.grid(row=0, column=2, padx=(0, 10))
        
        self.scan_button = ttk.Button(connection_frame, text="扫描串口", 
                                     command=self.scan_ports)
        self.scan_button.grid(row=0, column=3)
        
        # 状态显示区域
        status_frame = ttk.LabelFrame(main_frame, text="状态显示", padding="15")
        status_frame.grid(row=2, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(0, 20))
        
        # 实际温度显示
        actual_temp_frame = ttk.Frame(status_frame)
        actual_temp_frame.grid(row=0, column=0, sticky=tk.W, pady=(0, 15))
        
        ttk.Label(actual_temp_frame, text="实际温度:", 
                 font=("Arial", 14)).grid(row=0, column=0, padx=(0, 10))
        
        self.actual_temp_var = tk.StringVar(value="--.-")
        self.actual_temp_label = ttk.Label(actual_temp_frame, 
                                          textvariable=self.actual_temp_var,
                                          font=("Arial", 24, "bold"),
                                          foreground="red")
        self.actual_temp_label.grid(row=0, column=1, padx=(0, 30))
        
        ttk.Label(actual_temp_frame, text="°C", 
                 font=("Arial", 14)).grid(row=0, column=2)
        
        # 设定温度显示
        set_temp_frame = ttk.Frame(status_frame)
        set_temp_frame.grid(row=0, column=1, sticky=tk.W, pady=(0, 15))
        
        ttk.Label(set_temp_frame, text="设定温度:", 
                 font=("Arial", 14)).grid(row=0, column=0, padx=(0, 10))
        
        self.set_temp_var = tk.StringVar(value="--.-")
        self.set_temp_label = ttk.Label(set_temp_frame, 
                                       textvariable=self.set_temp_var,
                                       font=("Arial", 24, "bold"),
                                       foreground="blue")
        self.set_temp_label.grid(row=0, column=1, padx=(0, 30))
        
        ttk.Label(set_temp_frame, text="°C", 
                 font=("Arial", 14)).grid(row=0, column=2)
        
        # 运行状态显示
        status_display_frame = ttk.Frame(status_frame)
        status_display_frame.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))
        
        ttk.Label(status_display_frame, text="运行状态:", 
                 font=("Arial", 14)).grid(row=0, column=0, padx=(0, 10))
        
        self.status_var = tk.StringVar(value="未连接")
        self.status_label = ttk.Label(status_display_frame, 
                                     textvariable=self.status_var,
                                     font=("Arial", 16, "bold"))
        self.status_label.grid(row=0, column=1)
        
        # 爬坡速率显示
        ramp_frame = ttk.Frame(status_frame)
        ramp_frame.grid(row=2, column=0, columnspan=2, sticky=tk.W)
        
        ttk.Label(ramp_frame, text="爬坡速率:", 
                 font=("Arial", 14)).grid(row=0, column=0, padx=(0, 10))
        
        self.ramp_rate_var = tk.StringVar(value="--.-")
        self.ramp_rate_label = ttk.Label(ramp_frame, 
                                        textvariable=self.ramp_rate_var,
                                        font=("Arial", 16))
        self.ramp_rate_label.grid(row=0, column=1, padx=(0, 10))
        
        ttk.Label(ramp_frame, text="°C/s", 
                 font=("Arial", 14)).grid(row=0, column=2)
        
        # 温度控制区域
        control_frame = ttk.LabelFrame(main_frame, text="温度控制", padding="15")
        control_frame.grid(row=3, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(0, 20))
        
        # 温度设定
        temp_set_frame = ttk.Frame(control_frame)
        temp_set_frame.grid(row=0, column=0, sticky=tk.W, pady=(0, 15))
        
        ttk.Label(temp_set_frame, text="设定温度 (°C):").grid(row=0, column=0, padx=(0, 5))
        
        self.temp_entry_var = tk.StringVar(value="25.0")
        self.temp_entry = ttk.Entry(temp_set_frame, textvariable=self.temp_entry_var, width=10)
        self.temp_entry.grid(row=0, column=1, padx=(0, 10))
        
        self.set_temp_button = ttk.Button(temp_set_frame, text="设置温度", 
                                         command=self.set_temperature)
        self.set_temp_button.grid(row=0, column=2)
        
        # 温度滑块
        temp_slider_frame = ttk.Frame(control_frame)
        temp_slider_frame.grid(row=1, column=0, sticky=tk.W, pady=(0, 15))
        
        ttk.Label(temp_slider_frame, text="快速设置:").grid(row=0, column=0, padx=(0, 5))
        
        self.temp_slider_var = tk.DoubleVar(value=25.0)
        self.temp_slider = ttk.Scale(temp_slider_frame, 
                                    from_=1, to=80, 
                                    variable=self.temp_slider_var,
                                    orient=tk.HORIZONTAL,
                                    length=300,
                                    command=self.on_slider_change)
        self.temp_slider.grid(row=0, column=1, padx=(0, 10))
        
        self.slider_value_label = ttk.Label(temp_slider_frame, 
                                           textvariable=tk.StringVar(value="25.0°C"))
        self.slider_value_label.grid(row=0, column=2)
        
        # 最大温度限制设置
        max_temp_frame = ttk.Frame(control_frame)
        max_temp_frame.grid(row=2, column=0, sticky=tk.W, pady=(0, 15))
        
        ttk.Label(max_temp_frame, text="最大温度限制:").grid(row=0, column=0, padx=(0, 5))
        
        self.max_temp_var = tk.StringVar(value="80.0")
        self.max_temp_entry = ttk.Entry(max_temp_frame, textvariable=self.max_temp_var, width=10)
        self.max_temp_entry.grid(row=0, column=1, padx=(0, 10))
        
        self.set_max_temp_button = ttk.Button(max_temp_frame, text="设置上限", 
                                             command=self.set_max_temperature)
        self.set_max_temp_button.grid(row=0, column=2)
        
        ttk.Label(max_temp_frame, text="(安全上限: 140°C)").grid(row=0, column=3, padx=(10, 0))
        
        # 爬坡速率控制
        ramp_control_frame = ttk.Frame(control_frame)
        ramp_control_frame.grid(row=3, column=0, sticky=tk.W)
        
        ttk.Label(ramp_control_frame, text="爬坡速率 (°C/s):").grid(row=0, column=0, padx=(0, 5))
        
        self.ramp_entry_var = tk.StringVar(value="2.0")
        self.ramp_entry = ttk.Entry(ramp_control_frame, textvariable=self.ramp_entry_var, width=10)
        self.ramp_entry.grid(row=0, column=1, padx=(0, 10))
        
        self.set_ramp_button = ttk.Button(ramp_control_frame, text="设置速率", 
                                         command=self.set_ramp_rate)
        self.set_ramp_button.grid(row=0, column=2)
        
        # 设备控制区域
        device_frame = ttk.LabelFrame(main_frame, text="设备控制", padding="15")
        device_frame.grid(row=4, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(0, 20))
        
        # 控制按钮
        button_frame = ttk.Frame(device_frame)
        button_frame.grid(row=0, column=0, sticky=tk.W)
        
        self.start_button = ttk.Button(button_frame, text="启动恒温", 
                                      command=self.start_heating,
                                      width=15)
        self.start_button.grid(row=0, column=0, padx=(0, 10))
        
        self.stop_button = ttk.Button(button_frame, text="停止恒温", 
                                     command=self.stop_heating,
                                     width=15)
        self.stop_button.grid(row=0, column=1, padx=(0, 10))
        
        self.reset_button = ttk.Button(button_frame, text="重置为1°C", 
                                      command=self.reset_temperature,
                                      width=15)
        self.reset_button.grid(row=0, column=2)
        
        # 日志区域
        log_frame = ttk.LabelFrame(main_frame, text="系统日志", padding="10")
        log_frame.grid(row=5, column=0, columnspan=2, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        self.log_text = tk.Text(log_frame, height=8, width=80)
        self.log_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 添加滚动条
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        scrollbar.grid(row=0, column=1, sticky=(tk.N, tk.S))
        self.log_text.configure(yscrollcommand=scrollbar.set)
        
        # 配置网格权重
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(0, weight=1)
        
        # 初始禁用控制按钮
        self.set_control_buttons_state(tk.DISABLED)
    
    def scan_ports(self):
        """扫描可用串口"""
        ports = serial.tools.list_ports.comports()
        port_list = [port.device for port in ports]
        
        self.port_combo['values'] = port_list
        
        if port_list:
            self.port_combo.current(0)
        
        self.log_message(f"扫描到 {len(port_list)} 个可用串口")
    
    def toggle_connection(self):
        """连接/断开连接"""
        if self.controller and self.controller.connected:
            self.disconnect_controller()
        else:
            self.connect_controller()
    
    def connect_controller(self):
        """连接恒温加热器"""
        port = self.port_var.get()
        if not port:
            messagebox.showerror("错误", "请选择串口")
            return
        
        self.controller = TemperatureController(port)
        
        if self.controller.connect():
            self.connect_button.config(text="断开连接")
            self.set_control_buttons_state(tk.NORMAL)
            self.status_var.set("已连接")
            self.log_message(f"已连接到串口: {port}")
            
            # 连接成功后立即停止设备并设置为1°C
            self.initialize_controller()
            
            # 启动更新线程
            self.start_update_thread()
        else:
            messagebox.showerror("错误", f"无法连接到串口: {port}")
            self.controller = None
    
    def disconnect_controller(self):
        """断开连接"""
        if self.controller:
            # 停止设备
            self.controller.stop_heating()
            
            # 断开连接
            self.controller.disconnect()
            self.controller = None
            
            self.connect_button.config(text="连接")
            self.status_var.set("未连接")
            self.set_control_buttons_state(tk.DISABLED)
            
            # 停止更新线程
            self.stop_update_thread()
            
            self.log_message("已断开连接")
    
    def initialize_controller(self):
        """初始化控制器：停止设备并设置为1°C"""
        if not self.controller or not self.controller.connected:
            return
        
        try:
            # 停止设备
            if self.controller.stop_heating():
                self.log_message("设备已停止")
            
            # 设置温度为1°C
            if self.controller.set_temperature(1.0):
                self.log_message("设定温度已设置为1°C")
            
            # 读取当前设置
            self.controller.read_set_temperature()
            self.controller.read_actual_temperature()
            self.controller.read_ramp_rate()
            
        except Exception as e:
            self.log_message(f"初始化失败: {e}")
    
    def set_control_buttons_state(self, state):
        """设置控制按钮状态"""
        self.set_temp_button.config(state=state)
        self.set_ramp_button.config(state=state)
        self.start_button.config(state=state)
        self.stop_button.config(state=state)
        self.reset_button.config(state=state)
        self.temp_slider.config(state=state)
        self.set_max_temp_button.config(state=state)
    
    def log_message(self, message):
        """记录日志信息"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_entry = f"[{timestamp}] {message}\n"
        
        self.log_text.insert(tk.END, log_entry)
        self.log_text.see(tk.END)
    
    def on_slider_change(self, value):
        """滑块值改变事件"""
        temp_value = float(value)
        self.slider_value_label.config(text=f"{temp_value:.1f}°C")
    
    def set_temperature(self):
        """设置温度"""
        if not self.controller or not self.controller.connected:
            return
        
        try:
            temperature = float(self.temp_entry_var.get())
            
            # 检查温度范围
            if temperature < 1:
                messagebox.showerror("错误", "温度不能低于1°C")
                return
            
            if temperature > self.controller.safety_temp:
                messagebox.showerror("错误", f"温度不能超过安全上限{self.controller.safety_temp}°C")
                return
            
            if temperature > self.controller.max_temp:
                response = messagebox.askyesno("确认", 
                    f"设定温度{temperature}°C超过当前最大限制{self.controller.max_temp}°C，是否继续？")
                if not response:
                    return
            
            if self.controller.set_temperature(temperature):
                self.log_message(f"设定温度已设置为 {temperature:.1f}°C")
            else:
                messagebox.showerror("错误", "设置温度失败")
        except ValueError:
            messagebox.showerror("错误", "请输入有效的温度值")
    
    def set_max_temperature(self):
        """设置最大温度限制"""
        try:
            max_temp = float(self.max_temp_var.get())
            
            if max_temp < 1 or max_temp > self.controller.safety_temp:
                messagebox.showerror("错误", 
                    f"最大温度限制必须在1°C到{self.controller.safety_temp}°C之间")
                return
            
            self.controller.max_temp = max_temp
            self.temp_slider.config(to=max_temp)
            self.log_message(f"最大温度限制已设置为 {max_temp:.1f}°C")
        except ValueError:
            messagebox.showerror("错误", "请输入有效的温度值")
    
    def set_ramp_rate(self):
        """设置爬坡速率"""
        if not self.controller or not self.controller.connected:
            return
        
        try:
            rate = float(self.ramp_entry_var.get())
            
            if rate < 0:
                messagebox.showerror("错误", "爬坡速率不能为负数")
                return
            
            if self.controller.set_ramp_rate(rate):
                self.log_message(f"爬坡速率已设置为 {rate:.1f}°C/s")
            else:
                messagebox.showerror("错误", "设置爬坡速率失败")
        except ValueError:
            messagebox.showerror("错误", "请输入有效的速率值")
    
    def start_heating(self):
        """启动恒温加热"""
        if not self.controller or not self.controller.connected:
            return
        
        if self.controller.start_heating():
            self.status_var.set("运行中")
            self.status_label.config(foreground="green")
            self.log_message("恒温加热已启动")
        else:
            messagebox.showerror("错误", "启动恒温加热失败")
    
    def stop_heating(self):
        """停止恒温加热"""
        if not self.controller or not self.controller.connected:
            return
        
        if self.controller.stop_heating():
            self.status_var.set("已停止")
            self.status_label.config(foreground="red")
            self.log_message("恒温加热已停止")
        else:
            messagebox.showerror("错误", "停止恒温加热失败")
    
    def reset_temperature(self):
        """重置温度为1°C"""
        if not self.controller or not self.controller.connected:
            return
        
        if self.controller.set_temperature(1.0):
            self.temp_entry_var.set("1.0")
            self.temp_slider_var.set(1.0)
            self.slider_value_label.config(text="1.0°C")
            self.log_message("温度已重置为1°C")
        else:
            messagebox.showerror("错误", "重置温度失败")
    
    def start_update_thread(self):
        """启动更新线程"""
        if self.update_thread and self.update_thread.is_alive():
            return
        
        self.running = True
        self.update_thread = threading.Thread(target=self.update_status, daemon=True)
        self.update_thread.start()
        self.log_message("启动状态更新线程")
    
    def stop_update_thread(self):
        """停止更新线程"""
        self.running = False
        if self.update_thread:
            self.update_thread.join(timeout=2)
        self.log_message("停止状态更新线程")
    
    def update_status(self):
        """更新状态信息"""
        temp_update_interval = 0.31  # 温度更新间隔
        ramp_update_interval = 1.53  # 爬坡速率更新间隔
        
        last_temp_update = 0
        last_ramp_update = 0
        
        while self.running and self.controller and self.controller.connected:
            current_time = time.time()
            
            # 更新温度
            if current_time - last_temp_update >= temp_update_interval:
                self.update_temperature_display()
                last_temp_update = current_time
            
            # 更新爬坡速率
            if current_time - last_ramp_update >= ramp_update_interval:
                self.update_ramp_rate_display()
                last_ramp_update = current_time
            
            time.sleep(0.05)  # 降低CPU使用率
    
    def update_temperature_display(self):
        """更新温度显示"""
        if not self.controller or not self.controller.connected:
            return
        
        try:
            # 读取实际温度
            actual_temp = self.controller.read_actual_temperature()
            if actual_temp is not None:
                self.actual_temp_var.set(f"{actual_temp:.1f}")
                
                # 温度颜色指示
                if actual_temp > self.controller.max_temp:
                    self.actual_temp_label.config(foreground="orange")
                elif actual_temp > self.controller.max_temp * 0.8:
                    self.actual_temp_label.config(foreground="yellow")
                else:
                    self.actual_temp_label.config(foreground="red")
            
            # 读取设定温度
            set_temp = self.controller.read_set_temperature()
            if set_temp is not None:
                self.set_temp_var.set(f"{set_temp:.1f}")
                
                # 更新滑块位置
                if set_temp != self.temp_slider_var.get():
                    self.temp_slider_var.set(set_temp)
                    self.slider_value_label.config(text=f"{set_temp:.1f}°C")
                
        except Exception as e:
            print(f"更新温度显示失败: {e}")
    
    def update_ramp_rate_display(self):
        """更新爬坡速率显示"""
        if not self.controller or not self.controller.connected:
            return
        
        try:
            ramp_rate = self.controller.read_ramp_rate()
            if ramp_rate is not None:
                self.ramp_rate_var.set(f"{ramp_rate:.1f}")
        except Exception as e:
            print(f"更新爬坡速率显示失败: {e}")
    
    def on_closing(self):
        """窗口关闭事件处理"""
        self.running = False
        
        # 停止设备并断开连接
        if self.controller and self.controller.connected:
            self.controller.stop_heating()
            self.controller.disconnect()
        
        self.root.destroy()

# 主程序入口
if __name__ == "__main__":
    root = tk.Tk()
    app = TemperatureControllerGUI(root)
    
    # 设置窗口关闭事件
    root.protocol("WM_DELETE_WINDOW", app.on_closing)
    
    # 运行主循环
    root.mainloop()