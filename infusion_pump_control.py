import tkinter as tk
from tkinter import ttk, messagebox
import serial
import serial.tools.list_ports
import threading
import time
import queue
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
    def create_write_single_coil(slave_id, coil_addr, value):
        """创建写入单个线圈指令"""
        data = bytes([slave_id, 0x05, coil_addr >> 8, coil_addr & 0xFF, 
                      0xFF if value else 0x00, 0x00])
        crc = ModbusRTU.crc16(data)
        return data + bytes([crc & 0xFF, crc >> 8])
    
    @staticmethod
    def create_read_coils(slave_id, coil_addr, coil_count):
        """创建读取线圈指令"""
        data = bytes([slave_id, 0x01, coil_addr >> 8, coil_addr & 0xFF, 
                      coil_count >> 8, coil_count & 0xFF])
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
    
    @staticmethod
    def parse_read_coils(response):
        """解析读取线圈响应"""
        if len(response) < 4:
            return None
        
        slave_id = response[0]
        func_code = response[1]
        byte_count = response[2]
        
        if func_code != 0x01:
            return None
        
        # 解析线圈状态
        coil_status = []
        for i in range(byte_count):
            byte_val = response[3 + i]
            for bit in range(8):
                coil_status.append((byte_val >> bit) & 0x01)
        
        return coil_status

class InfusionPump:
    """输液泵类"""
    
    def __init__(self, pump_id, port, baudrate=9600, timeout=1):
        self.pump_id = pump_id
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.serial = None
        self.slave_id = 0x01  # 默认从机地址
        self.connected = False
        self.running = False
        self.pressure = 0.0
        self.current_flow = 0.0
        self.set_flow = 0.0
        self.alarm_threshold = 38.50  # 压力报警阈值
        
    def connect(self):
        """连接输液泵"""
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
            print(f"泵{self.pump_id}连接失败: {e}")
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
            print(f"泵{self.pump_id}通信错误: {e}")
            return None
    
    # ========== 输液泵控制函数 ==========
    
    def read_pressure(self):
        """读取压力值 (MPa)"""
        command = ModbusRTU.create_read_holding_registers(self.slave_id, 0x0004, 1)
        response = self.send_command(command)
        
        if response:
            values = ModbusRTU.parse_read_holding_registers(response)
            if values and len(values) > 0:
                self.pressure = values[0] / 100.0  # 转换为MPa
                return self.pressure
        
        return None
    
    def read_current_flow(self):
        """读取当前流速 (mL/min)"""
        command = ModbusRTU.create_read_holding_registers(self.slave_id, 0x0005, 1)
        response = self.send_command(command)
        
        if response:
            values = ModbusRTU.parse_read_holding_registers(response)
            if values and len(values) > 0:
                self.current_flow = values[0] / 1000.0  # 转换为mL/min
                return self.current_flow
        
        return None
    
    def set_flow_rate(self, flow_rate):
        """设置流速 (mL/min)"""
        if flow_rate < 0:
            return False
        
        # 将流速乘以1000转换为整数
        flow_int = int(flow_rate * 1000)
        
        command = ModbusRTU.create_write_single_register(self.slave_id, 0x0005, flow_int)
        response = self.send_command(command)
        
        if response and len(response) >= 8:
            self.set_flow = flow_rate
            return True
        
        return False
    
    def read_pump_status(self):
        """读取泵运行状态"""
        command = ModbusRTU.create_read_coils(self.slave_id, 0x0001, 1)
        response = self.send_command(command)
        
        if response:
            status = ModbusRTU.parse_read_coils(response)
            if status and len(status) > 0:
                self.running = (status[0] == 1)
                return self.running
        
        return None
    
    def start_pump(self):
        """启动泵"""
        command = ModbusRTU.create_write_single_coil(self.slave_id, 0x0001, True)
        response = self.send_command(command)
        
        if response and len(response) >= 8:
            self.running = True
            return True
        
        return False
    
    def stop_pump(self):
        """停止泵"""
        command = ModbusRTU.create_write_single_coil(self.slave_id, 0x0001, False)
        response = self.send_command(command)
        
        if response and len(response) >= 8:
            self.running = False
            return True
        
        return False
    
    def check_pressure_alarm(self):
        """检查压力报警"""
        if self.pressure >= self.alarm_threshold:
            return True
        return False

class InfusionPumpGUI:
    """输液泵GUI界面"""
    
    def __init__(self, root):
        self.root = root
        self.root.title("Modbus RTU 输液泵控制程序")
        self.root.geometry("900x700")
        
        self.pump_a = None
        self.pump_b = None
        self.update_thread = None
        self.running = False
        self.alarm_active = False
        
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
        title_label = ttk.Label(main_frame, text="双通道输液泵控制系统", 
                                font=("Arial", 16, "bold"))
        title_label.grid(row=0, column=0, columnspan=2, pady=(0, 20))
        
        # 通道A设置区域
        pump_a_frame = ttk.LabelFrame(main_frame, text="通道A设置", padding="10")
        pump_a_frame.grid(row=1, column=0, sticky=(tk.W, tk.E), padx=(0, 5), pady=(0, 10))
        
        ttk.Label(pump_a_frame, text="串口选择:").grid(row=0, column=0, padx=(0, 5))
        
        self.port_a_var = tk.StringVar()
        self.port_a_combo = ttk.Combobox(pump_a_frame, textvariable=self.port_a_var, width=15)
        self.port_a_combo.grid(row=0, column=1, padx=(0, 10))
        
        self.connect_a_button = ttk.Button(pump_a_frame, text="连接", 
                                          command=lambda: self.toggle_connection('A'))
        self.connect_a_button.grid(row=0, column=2)
        
        # 通道B设置区域
        pump_b_frame = ttk.LabelFrame(main_frame, text="通道B设置", padding="10")
        pump_b_frame.grid(row=1, column=1, sticky=(tk.W, tk.E), padx=(5, 0), pady=(0, 10))
        
        ttk.Label(pump_b_frame, text="串口选择:").grid(row=0, column=0, padx=(0, 5))
        
        self.port_b_var = tk.StringVar()
        self.port_b_combo = ttk.Combobox(pump_b_frame, textvariable=self.port_b_var, width=15)
        self.port_b_combo.grid(row=0, column=1, padx=(0, 10))
        
        self.connect_b_button = ttk.Button(pump_b_frame, text="连接", 
                                          command=lambda: self.toggle_connection('B'))
        self.connect_b_button.grid(row=0, column=2)
        
        # 扫描按钮
        self.scan_button = ttk.Button(main_frame, text="扫描串口", command=self.scan_ports)
        self.scan_button.grid(row=2, column=0, columnspan=2, pady=(0, 20))
        
        # 通道A控制区域
        control_a_frame = ttk.LabelFrame(main_frame, text="通道A控制", padding="15")
        control_a_frame.grid(row=3, column=0, sticky=(tk.W, tk.E, tk.N, tk.S), 
                            padx=(0, 5), pady=(0, 10))
        
        # 泵状态显示
        status_a_frame = ttk.Frame(control_a_frame)
        status_a_frame.grid(row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))
        
        ttk.Label(status_a_frame, text="泵状态:").grid(row=0, column=0, padx=(0, 5))
        
        self.status_a_var = tk.StringVar(value="未连接")
        self.status_a_label = ttk.Label(status_a_frame, textvariable=self.status_a_var, 
                                       font=("Arial", 12), width=10)
        self.status_a_label.grid(row=0, column=1, padx=(0, 20))
        
        # 流速控制
        flow_a_frame = ttk.Frame(control_a_frame)
        flow_a_frame.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))
        
        ttk.Label(flow_a_frame, text="设定流速 (mL/min):").grid(row=0, column=0, padx=(0, 5))
        
        self.flow_a_var = tk.StringVar(value="0.500")
        self.flow_a_entry = ttk.Entry(flow_a_frame, textvariable=self.flow_a_var, width=10)
        self.flow_a_entry.grid(row=0, column=1, padx=(0, 10))
        
        self.set_flow_a_button = ttk.Button(flow_a_frame, text="设置流速", 
                                           command=lambda: self.set_flow_rate('A'))
        self.set_flow_a_button.grid(row=0, column=2)
        
        # 泵控制按钮
        button_a_frame = ttk.Frame(control_a_frame)
        button_a_frame.grid(row=2, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))
        
        self.start_a_button = ttk.Button(button_a_frame, text="启动泵", 
                                        command=lambda: self.start_pump('A'))
        self.start_a_button.grid(row=0, column=0, padx=(0, 10))
        
        self.stop_a_button = ttk.Button(button_a_frame, text="停止泵", 
                                       command=lambda: self.stop_pump('A'))
        self.stop_a_button.grid(row=0, column=1)
        
        # 参数显示
        params_a_frame = ttk.Frame(control_a_frame)
        params_a_frame.grid(row=3, column=0, columnspan=2, sticky=tk.W)
        
        # 当前流速显示
        ttk.Label(params_a_frame, text="当前流速:").grid(row=0, column=0, padx=(0, 5))
        
        self.current_flow_a_var = tk.StringVar(value="0.000")
        self.current_flow_a_label = ttk.Label(params_a_frame, 
                                             textvariable=self.current_flow_a_var,
                                             font=("Arial", 12), width=8)
        self.current_flow_a_label.grid(row=0, column=1, padx=(0, 20))
        
        # 压力显示
        ttk.Label(params_a_frame, text="压力:").grid(row=0, column=2, padx=(0, 5))
        
        self.pressure_a_var = tk.StringVar(value="0.00")
        self.pressure_a_label = ttk.Label(params_a_frame, 
                                         textvariable=self.pressure_a_var,
                                         font=("Arial", 12), width=8)
        self.pressure_a_label.grid(row=0, column=3)
        
        # 通道B控制区域
        control_b_frame = ttk.LabelFrame(main_frame, text="通道B控制", padding="15")
        control_b_frame.grid(row=3, column=1, sticky=(tk.W, tk.E, tk.N, tk.S), 
                            padx=(5, 0), pady=(0, 10))
        
        # 泵状态显示
        status_b_frame = ttk.Frame(control_b_frame)
        status_b_frame.grid(row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))
        
        ttk.Label(status_b_frame, text="泵状态:").grid(row=0, column=0, padx=(0, 5))
        
        self.status_b_var = tk.StringVar(value="未连接")
        self.status_b_label = ttk.Label(status_b_frame, textvariable=self.status_b_var, 
                                       font=("Arial", 12), width=10)
        self.status_b_label.grid(row=0, column=1, padx=(0, 20))
        
        # 流速控制
        flow_b_frame = ttk.Frame(control_b_frame)
        flow_b_frame.grid(row=1, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))
        
        ttk.Label(flow_b_frame, text="设定流速 (mL/min):").grid(row=0, column=0, padx=(0, 5))
        
        self.flow_b_var = tk.StringVar(value="0.500")
        self.flow_b_entry = ttk.Entry(flow_b_frame, textvariable=self.flow_b_var, width=10)
        self.flow_b_entry.grid(row=0, column=1, padx=(0, 10))
        
        self.set_flow_b_button = ttk.Button(flow_b_frame, text="设置流速", 
                                           command=lambda: self.set_flow_rate('B'))
        self.set_flow_b_button.grid(row=0, column=2)
        
        # 泵控制按钮
        button_b_frame = ttk.Frame(control_b_frame)
        button_b_frame.grid(row=2, column=0, columnspan=2, sticky=tk.W, pady=(0, 10))
        
        self.start_b_button = ttk.Button(button_b_frame, text="启动泵", 
                                        command=lambda: self.start_pump('B'))
        self.start_b_button.grid(row=0, column=0, padx=(0, 10))
        
        self.stop_b_button = ttk.Button(button_b_frame, text="停止泵", 
                                       command=lambda: self.stop_pump('B'))
        self.stop_b_button.grid(row=0, column=1)
        
        # 参数显示
        params_b_frame = ttk.Frame(control_b_frame)
        params_b_frame.grid(row=3, column=0, columnspan=2, sticky=tk.W)
        
        # 当前流速显示
        ttk.Label(params_b_frame, text="当前流速:").grid(row=0, column=0, padx=(0, 5))
        
        self.current_flow_b_var = tk.StringVar(value="0.000")
        self.current_flow_b_label = ttk.Label(params_b_frame, 
                                             textvariable=self.current_flow_b_var,
                                             font=("Arial", 12), width=8)
        self.current_flow_b_label.grid(row=0, column=1, padx=(0, 20))
        
        # 压力显示
        ttk.Label(params_b_frame, text="压力:").grid(row=0, column=2, padx=(0, 5))
        
        self.pressure_b_var = tk.StringVar(value="0.00")
        self.pressure_b_label = ttk.Label(params_b_frame, 
                                         textvariable=self.pressure_b_var,
                                         font=("Arial", 12), width=8)
        self.pressure_b_label.grid(row=0, column=3)
        
        # 报警设置区域
        alarm_frame = ttk.LabelFrame(main_frame, text="安全设置", padding="10")
        alarm_frame.grid(row=4, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(0, 10))
        
        ttk.Label(alarm_frame, text="压力报警阈值 (MPa):").grid(row=0, column=0, padx=(0, 5))
        
        self.alarm_threshold_var = tk.StringVar(value="38.50")
        self.alarm_threshold_entry = ttk.Entry(alarm_frame, textvariable=self.alarm_threshold_var, width=10)
        self.alarm_threshold_entry.grid(row=0, column=1, padx=(0, 10))
        
        self.set_alarm_button = ttk.Button(alarm_frame, text="设置阈值", command=self.set_alarm_threshold)
        self.set_alarm_button.grid(row=0, column=2, padx=(0, 10))
        
        self.alarm_status_var = tk.StringVar(value="正常")
        self.alarm_status_label = ttk.Label(alarm_frame, textvariable=self.alarm_status_var,
                                           font=("Arial", 12), foreground="green")
        self.alarm_status_label.grid(row=0, column=3)
        
        # 紧急停止按钮
        self.emergency_stop_button = ttk.Button(alarm_frame, text="紧急停止", 
                                               command=self.emergency_stop,
                                               style="Emergency.TButton")
        self.emergency_stop_button.grid(row=0, column=4, padx=(20, 0))
        
        # 创建紧急按钮样式
        style = ttk.Style()
        style.configure("Emergency.TButton", foreground="white", background="red", 
                       font=("Arial", 12, "bold"))
        
        # 日志区域
        log_frame = ttk.LabelFrame(main_frame, text="系统日志", padding="10")
        log_frame.grid(row=5, column=0, columnspan=2, sticky=(tk.W, tk.E, tk.N, tk.S), pady=(0, 10))
        
        self.log_text = tk.Text(log_frame, height=10, width=80)
        self.log_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
        # 添加滚动条
        scrollbar = ttk.Scrollbar(log_frame, orient="vertical", command=self.log_text.yview)
        scrollbar.grid(row=0, column=1, sticky=(tk.N, tk.S))
        self.log_text.configure(yscrollcommand=scrollbar.set)
        
        # 配置网格权重
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(0, weight=1)
        main_frame.columnconfigure(0, weight=1)
        main_frame.columnconfigure(1, weight=1)
        
        # 初始禁用控制按钮
        self.set_pump_buttons_state('A', tk.DISABLED)
        self.set_pump_buttons_state('B', tk.DISABLED)
    
    def scan_ports(self):
        """扫描可用串口"""
        ports = serial.tools.list_ports.comports()
        port_list = [port.device for port in ports]
        
        self.port_a_combo['values'] = port_list
        self.port_b_combo['values'] = port_list
        
        if port_list:
            if len(port_list) >= 1:
                self.port_a_combo.current(0)
            if len(port_list) >= 2:
                self.port_b_combo.current(1)
        
        self.log_message(f"扫描到 {len(port_list)} 个可用串口")
    
    def toggle_connection(self, pump_id):
        """连接/断开连接"""
        if pump_id == 'A':
            if self.pump_a and self.pump_a.connected:
                self.disconnect_pump('A')
            else:
                self.connect_pump('A')
        elif pump_id == 'B':
            if self.pump_b and self.pump_b.connected:
                self.disconnect_pump('B')
            else:
                self.connect_pump('B')
    
    def connect_pump(self, pump_id):
        """连接输液泵"""
        if pump_id == 'A':
            port = self.port_a_var.get()
            if not port:
                messagebox.showerror("错误", "请选择通道A的串口")
                return
            
            self.pump_a = InfusionPump(pump_id, port)
            pump = self.pump_a
            button = self.connect_a_button
            status_var = self.status_a_var
        else:
            port = self.port_b_var.get()
            if not port:
                messagebox.showerror("错误", "请选择通道B的串口")
                return
            
            self.pump_b = InfusionPump(pump_id, port)
            pump = self.pump_b
            button = self.connect_b_button
            status_var = self.status_b_var
        
        if pump.connect():
            button.config(text="断开连接")
            self.set_pump_buttons_state(pump_id, tk.NORMAL)
            status_var.set("已连接")
            self.log_message(f"通道{pump_id} 已连接到串口: {port}")
            
            # 如果两个泵都连接了，启动更新线程
            if self.check_both_connected():
                self.start_update_thread()
        else:
            messagebox.showerror("错误", f"通道{pump_id} 无法连接到串口: {port}")
            if pump_id == 'A':
                self.pump_a = None
            else:
                self.pump_b = None
    
    def disconnect_pump(self, pump_id):
        """断开连接"""
        if pump_id == 'A' and self.pump_a:
            self.pump_a.disconnect()
            self.pump_a = None
            self.connect_a_button.config(text="连接")
            self.status_a_var.set("未连接")
            self.set_pump_buttons_state('A', tk.DISABLED)
            self.log_message("通道A 已断开连接")
        elif pump_id == 'B' and self.pump_b:
            self.pump_b.disconnect()
            self.pump_b = None
            self.connect_b_button.config(text="连接")
            self.status_b_var.set("未连接")
            self.set_pump_buttons_state('B', tk.DISABLED)
            self.log_message("通道B 已断开连接")
        
        # 如果至少一个泵断开，停止更新线程
        if not self.check_both_connected():
            self.stop_update_thread()
    
    def check_both_connected(self):
        """检查两个泵是否都连接"""
        a_connected = self.pump_a and self.pump_a.connected
        b_connected = self.pump_b and self.pump_b.connected
        return a_connected or b_connected
    
    def set_pump_buttons_state(self, pump_id, state):
        """设置泵控制按钮状态"""
        if pump_id == 'A':
            self.set_flow_a_button.config(state=state)
            self.start_a_button.config(state=state)
            self.stop_a_button.config(state=state)
        else:
            self.set_flow_b_button.config(state=state)
            self.start_b_button.config(state=state)
            self.stop_b_button.config(state=state)
    
    def log_message(self, message):
        """记录日志信息"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_entry = f"[{timestamp}] {message}\n"
        
        self.log_text.insert(tk.END, log_entry)
        self.log_text.see(tk.END)
    
    def set_flow_rate(self, pump_id):
        """设置流速"""
        if pump_id == 'A':
            pump = self.pump_a
            flow_var = self.flow_a_var
        else:
            pump = self.pump_b
            flow_var = self.flow_b_var
        
        if not pump or not pump.connected:
            return
        
        try:
            flow_rate = float(flow_var.get())
            if flow_rate < 0:
                messagebox.showerror("错误", "流速不能为负数")
                return
            
            if pump.set_flow_rate(flow_rate):
                self.log_message(f"通道{pump_id} 流速已设置为 {flow_rate:.3f} mL/min")
            else:
                messagebox.showerror("错误", f"通道{pump_id} 设置流速失败")
        except ValueError:
            messagebox.showerror("错误", "请输入有效的流速值")
    
    def start_pump(self, pump_id):
        """启动泵"""
        if pump_id == 'A':
            pump = self.pump_a
        else:
            pump = self.pump_b
        
        if not pump or not pump.connected:
            return
        
        if pump.start_pump():
            self.log_message(f"通道{pump_id} 已启动")
        else:
            messagebox.showerror("错误", f"通道{pump_id} 启动失败")
    
    def stop_pump(self, pump_id):
        """停止泵"""
        if pump_id == 'A':
            pump = self.pump_a
        else:
            pump = self.pump_b
        
        if not pump or not pump.connected:
            return
        
        if pump.stop_pump():
            self.log_message(f"通道{pump_id} 已停止")
        else:
            messagebox.showerror("错误", f"通道{pump_id} 停止失败")
    
    def set_alarm_threshold(self):
        """设置报警阈值"""
        try:
            threshold = float(self.alarm_threshold_var.get())
            if threshold <= 0:
                messagebox.showerror("错误", "报警阈值必须大于0")
                return
            
            if self.pump_a:
                self.pump_a.alarm_threshold = threshold
            if self.pump_b:
                self.pump_b.alarm_threshold = threshold
            
            self.log_message(f"压力报警阈值已设置为 {threshold:.2f} MPa")
        except ValueError:
            messagebox.showerror("错误", "请输入有效的阈值")
    
    def emergency_stop(self):
        """紧急停止"""
        self.log_message("执行紧急停止操作")
        
        # 停止两个泵
        if self.pump_a and self.pump_a.connected:
            self.pump_a.stop_pump()
        
        if self.pump_b and self.pump_b.connected:
            self.pump_b.stop_pump()
        
        self.alarm_active = False
        self.alarm_status_var.set("正常")
        self.alarm_status_label.config(foreground="green")
        
        messagebox.showwarning("紧急停止", "所有泵已停止")
    
    def check_pressure_alarm(self):
        """检查压力报警"""
        alarm_triggered = False
        
        # 检查通道A
        if self.pump_a and self.pump_a.connected:
            if self.pump_a.check_pressure_alarm():
                alarm_triggered = True
                self.log_message(f"警告: 通道A 压力过高 ({self.pump_a.pressure:.2f} MPa)")
        
        # 检查通道B
        if self.pump_b and self.pump_b.connected:
            if self.pump_b.check_pressure_alarm():
                alarm_triggered = True
                self.log_message(f"警告: 通道B 压力过高 ({self.pump_b.pressure:.2f} MPa)")
        
        # 如果触发报警
        if alarm_triggered and not self.alarm_active:
            self.alarm_active = True
            self.alarm_status_var.set("报警!")
            self.alarm_status_label.config(foreground="red")
            
            # 弹出警告框
            self.root.after(100, lambda: messagebox.showerror(
                "压力报警", 
                f"压力超过报警阈值 {self.alarm_threshold_var.get()} MPa!\n所有泵已自动停止。"
            ))
            
            # 紧急停止
            self.emergency_stop()
        
        return alarm_triggered
    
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
        status_update_interval = 1.37  # 泵状态更新间隔
        data_update_interval = 0.53    # 数据更新间隔
        
        last_status_update = 0
        last_data_update = 0
        
        while self.running:
            current_time = time.time()
            
            # 更新泵状态
            if current_time - last_status_update >= status_update_interval:
                self.update_pump_status()
                last_status_update = current_time
            
            # 更新数据
            if current_time - last_data_update >= data_update_interval:
                self.update_pump_data()
                
                # 检查压力报警
                self.check_pressure_alarm()
                
                last_data_update = current_time
            
            time.sleep(0.1)  # 降低CPU使用率
    
    def update_pump_status(self):
        """更新泵状态"""
        # 更新通道A状态
        if self.pump_a and self.pump_a.connected:
            try:
                status = self.pump_a.read_pump_status()
                if status is not None:
                    self.status_a_var.set("运行中" if status else "已停止")
            except Exception as e:
                print(f"更新通道A状态失败: {e}")
        
        # 更新通道B状态
        if self.pump_b and self.pump_b.connected:
            try:
                status = self.pump_b.read_pump_status()
                if status is not None:
                    self.status_b_var.set("运行中" if status else "已停止")
            except Exception as e:
                print(f"更新通道B状态失败: {e}")
    
    def update_pump_data(self):
        """更新泵数据"""
        # 更新通道A数据
        if self.pump_a and self.pump_a.connected:
            try:
                # 读取当前流速
                flow = self.pump_a.read_current_flow()
                if flow is not None:
                    self.current_flow_a_var.set(f"{flow:.3f}")
                
                # 读取压力
                pressure = self.pump_a.read_pressure()
                if pressure is not None:
                    self.pressure_a_var.set(f"{pressure:.2f}")
            except Exception as e:
                print(f"更新通道A数据失败: {e}")
        
        # 更新通道B数据
        if self.pump_b and self.pump_b.connected:
            try:
                # 读取当前流速
                flow = self.pump_b.read_current_flow()
                if flow is not None:
                    self.current_flow_b_var.set(f"{flow:.3f}")
                
                # 读取压力
                pressure = self.pump_b.read_pressure()
                if pressure is not None:
                    self.pressure_b_var.set(f"{pressure:.2f}")
            except Exception as e:
                print(f"更新通道B数据失败: {e}")
    
    def on_closing(self):
        """窗口关闭事件处理"""
        self.running = False
        
        # 停止两个泵
        if self.pump_a and self.pump_a.connected:
            self.pump_a.stop_pump()
            self.pump_a.disconnect()
        
        if self.pump_b and self.pump_b.connected:
            self.pump_b.stop_pump()
            self.pump_b.disconnect()
        
        self.root.destroy()

# 主程序入口
if __name__ == "__main__":
    root = tk.Tk()
    app = InfusionPumpGUI(root)
    
    # 设置窗口关闭事件
    root.protocol("WM_DELETE_WINDOW", app.on_closing)
    
    # 运行主循环
    root.mainloop()