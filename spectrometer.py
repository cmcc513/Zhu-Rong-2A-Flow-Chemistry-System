import tkinter as tk
from tkinter import ttk, messagebox
import serial
import serial.tools.list_ports
import threading
import time
import struct
from datetime import datetime
import queue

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

class SpectrometerController:
    """光谱仪控制器类"""
    
    def __init__(self, port, baudrate=9600, timeout=1):
        self.port = port
        self.baudrate = baudrate
        self.timeout = timeout
        self.serial = None
        self.slave_id = 0x01  # 默认从机地址
        self.connected = False
        self.lamp_status = False
        self.wavelength1 = 254
        self.wavelength2 = 0
        self.absorbance1 = 0.0
        self.absorbance2 = 0.0
        self.is_dual_wavelength = False
        
    def connect(self):
        """连接光谱仪"""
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
            print(f"连接失败: {e}")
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
            print(f"通信错误: {e}")
            return None
    
    # ========== 光谱仪控制函数 ==========
    
    def read_wavelength1(self):
        """读取波长1"""
        command = ModbusRTU.create_read_holding_registers(self.slave_id, 0x0002, 1)
        response = self.send_command(command)
        
        if response:
            values = ModbusRTU.parse_read_holding_registers(response)
            if values and len(values) > 0:
                self.wavelength1 = values[0]
                return self.wavelength1
        
        return None
    
    def set_wavelength1(self, wavelength):
        """设置波长1 (190-700 nm)"""
        if wavelength < 190 or wavelength > 700:
            return False
        
        command = ModbusRTU.create_write_single_register(self.slave_id, 0x0002, wavelength)
        response = self.send_command(command)
        
        if response and len(response) >= 8:
            self.wavelength1 = wavelength
            return True
        
        return False
    
    def read_wavelength2(self):
        """读取波长2"""
        command = ModbusRTU.create_read_holding_registers(self.slave_id, 0x0003, 1)
        response = self.send_command(command)
        
        if response:
            values = ModbusRTU.parse_read_holding_registers(response)
            if values and len(values) > 0:
                self.wavelength2 = values[0]
                self.is_dual_wavelength = (self.wavelength2 != 0)
                return self.wavelength2
        
        return None
    
    def set_wavelength2(self, wavelength):
        """设置波长2 (0或190-700 nm)"""
        if wavelength != 0 and (wavelength < 190 or wavelength > 700):
            return False
        
        command = ModbusRTU.create_write_single_register(self.slave_id, 0x0003, wavelength)
        response = self.send_command(command)
        
        if response and len(response) >= 8:
            self.wavelength2 = wavelength
            self.is_dual_wavelength = (wavelength != 0)
            return True
        
        return False
    
    def read_lamp_status(self):
        """读取灯状态"""
        # 注意：这里使用读取保持寄存器模拟读取线圈状态
        # 实际应用中可能需要根据设备手册调整
        command = ModbusRTU.create_read_holding_registers(self.slave_id, 0x0001, 1)
        response = self.send_command(command)
        
        if response:
            values = ModbusRTU.parse_read_holding_registers(response)
            if values and len(values) > 0:
                self.lamp_status = (values[0] != 0)
                return self.lamp_status
        
        return None
    
    def turn_on_lamp(self):
        """开启灯"""
        command = ModbusRTU.create_write_single_coil(self.slave_id, 0x0001, True)
        response = self.send_command(command)
        
        if response and len(response) >= 8:
            self.lamp_status = True
            return True
        
        return False
    
    def turn_off_lamp(self):
        """关闭灯"""
        command = ModbusRTU.create_write_single_coil(self.slave_id, 0x0001, False)
        response = self.send_command(command)
        
        if response and len(response) >= 8:
            self.lamp_status = False
            return True
        
        return False
    
    def initialize_wavelength(self):
        """波长初始化"""
        command = ModbusRTU.create_write_single_coil(self.slave_id, 0x0002, True)
        response = self.send_command(command)
        
        return response is not None and len(response) >= 8
    
    def zero_absorbance(self):
        """吸光度调零"""
        command = ModbusRTU.create_write_single_coil(self.slave_id, 0x0003, True)
        response = self.send_command(command)
        
        return response is not None and len(response) >= 8
    
    def read_absorbance1(self):
        """读取波长1的吸光度"""
        command = ModbusRTU.create_read_holding_registers(self.slave_id, 0x0013, 2)
        response = self.send_command(command)
        
        if response:
            values = ModbusRTU.parse_read_holding_registers(response)
            if values and len(values) >= 2:
                # 将两个16位寄存器组合成32位整数
                raw_value = (values[0] << 16) + values[1]
                if raw_value > 2147483647:  # 处理可能的负数情况
                    raw_value -= 4294967296
                #print(f"原始吸光度值 (波长1): {raw_value}, 数据类型: {type(raw_value)}")
                # 转换为吸光度值 (需要根据实际设备校准)
                self.absorbance1 = raw_value / 1000000.0
                return self.absorbance1
        
        return None
    
    def read_absorbance2(self):
        """读取波长2的吸光度"""
        command = ModbusRTU.create_read_holding_registers(self.slave_id, 0x0015, 2)
        response = self.send_command(command)
        
        if response:
            values = ModbusRTU.parse_read_holding_registers(response)
            if values and len(values) >= 2:
                # 将两个16位寄存器组合成32位整数
                raw_value = (values[0] << 16) + values[1]
                if raw_value > 2147483647:  # 处理可能的负数情况
                    raw_value -= 4294967296
                # 转换为吸光度值 (需要根据实际设备校准)
                self.absorbance2 = raw_value / 1000000.0
                return self.absorbance2
        
        return None

class SpectrometerGUI:
    """光谱仪GUI界面"""
    
    def __init__(self, root):
        self.root = root
        self.root.title("Modbus RTU 光谱仪控制程序")
        self.root.geometry("800x600")
        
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
        
        # 串口选择区域
        port_frame = ttk.LabelFrame(main_frame, text="串口设置", padding="10")
        port_frame.grid(row=0, column=0, columnspan=2, sticky=(tk.W, tk.E), pady=(0, 10))
        
        ttk.Label(port_frame, text="选择串口:").grid(row=0, column=0, padx=(0, 5))
        
        self.port_var = tk.StringVar()
        self.port_combo = ttk.Combobox(port_frame, textvariable=self.port_var, width=15)
        self.port_combo.grid(row=0, column=1, padx=(0, 10))
        
        self.scan_button = ttk.Button(port_frame, text="扫描串口", command=self.scan_ports)
        self.scan_button.grid(row=0, column=2, padx=(0, 10))
        
        self.connect_button = ttk.Button(port_frame, text="连接", command=self.toggle_connection)
        self.connect_button.grid(row=0, column=3)
        
        # 状态显示区域
        status_frame = ttk.LabelFrame(main_frame, text="状态信息", padding="10")
        status_frame.grid(row=1, column=0, sticky=(tk.W, tk.E, tk.N, tk.S), pady=(0, 10))
        
        self.status_text = tk.Text(status_frame, height=4, width=50)
        self.status_text.grid(row=0, column=0, sticky=(tk.W, tk.E))
        
        # 控制区域
        control_frame = ttk.LabelFrame(main_frame, text="光谱仪控制", padding="10")
        control_frame.grid(row=2, column=0, sticky=(tk.W, tk.E), pady=(0, 10))
        
        # 灯控制
        lamp_frame = ttk.Frame(control_frame)
        lamp_frame.grid(row=0, column=0, sticky=tk.W, pady=(0, 5))
        
        ttk.Label(lamp_frame, text="光源:").grid(row=0, column=0, padx=(0, 5))
        
        self.lamp_status_var = tk.StringVar(value="关闭")
        self.lamp_status_label = ttk.Label(lamp_frame, textvariable=self.lamp_status_var, width=10)
        self.lamp_status_label.grid(row=0, column=1, padx=(0, 10))
        
        self.lamp_on_button = ttk.Button(lamp_frame, text="开灯", command=self.turn_on_lamp)
        self.lamp_on_button.grid(row=0, column=2, padx=(0, 5))
        
        self.lamp_off_button = ttk.Button(lamp_frame, text="关灯", command=self.turn_off_lamp)
        self.lamp_off_button.grid(row=0, column=3)
        
        # 波长控制
        wavelength_frame = ttk.Frame(control_frame)
        wavelength_frame.grid(row=1, column=0, sticky=tk.W, pady=(0, 5))
        
        ttk.Label(wavelength_frame, text="波长1 (nm):").grid(row=0, column=0, padx=(0, 5))
        
        self.wavelength1_var = tk.StringVar(value="254")
        self.wavelength1_entry = ttk.Entry(wavelength_frame, textvariable=self.wavelength1_var, width=10)
        self.wavelength1_entry.grid(row=0, column=1, padx=(0, 5))
        
        self.set_wavelength1_button = ttk.Button(wavelength_frame, text="设置", 
                                                 command=lambda: self.set_wavelength(1))
        self.set_wavelength1_button.grid(row=0, column=2, padx=(0, 10))
        
        ttk.Label(wavelength_frame, text="波长2 (nm):").grid(row=0, column=3, padx=(0, 5))
        
        self.wavelength2_var = tk.StringVar(value="0")
        self.wavelength2_entry = ttk.Entry(wavelength_frame, textvariable=self.wavelength2_var, width=10)
        self.wavelength2_entry.grid(row=0, column=4, padx=(0, 5))
        
        self.set_wavelength2_button = ttk.Button(wavelength_frame, text="设置", 
                                                 command=lambda: self.set_wavelength(2))
        self.set_wavelength2_button.grid(row=0, column=5, padx=(0, 10))
        
        # 功能按钮
        button_frame = ttk.Frame(control_frame)
        button_frame.grid(row=2, column=0, sticky=tk.W, pady=(0, 5))
        
        self.init_button = ttk.Button(button_frame, text="波长初始化", command=self.initialize_wavelength)
        self.init_button.grid(row=0, column=0, padx=(0, 10))
        
        self.zero_button = ttk.Button(button_frame, text="吸光度调零", command=self.zero_absorbance)
        self.zero_button.grid(row=0, column=1)
        
        # 吸光度显示区域
        absorbance_frame = ttk.LabelFrame(main_frame, text="吸光度读数", padding="10")
        absorbance_frame.grid(row=3, column=0, sticky=(tk.W, tk.E), pady=(0, 10))
        
        ttk.Label(absorbance_frame, text="波长1吸光度:").grid(row=0, column=0, padx=(0, 5))
        
        self.absorbance1_var = tk.StringVar(value="0.00000")
        self.absorbance1_label = ttk.Label(absorbance_frame, textvariable=self.absorbance1_var, 
                                          font=("Arial", 14), width=15)
        self.absorbance1_label.grid(row=0, column=1, padx=(0, 20))
        
        ttk.Label(absorbance_frame, text="波长2吸光度:").grid(row=0, column=2, padx=(0, 5))
        
        self.absorbance2_var = tk.StringVar(value="0.00000")
        self.absorbance2_label = ttk.Label(absorbance_frame, textvariable=self.absorbance2_var, 
                                          font=("Arial", 14), width=15)
        self.absorbance2_label.grid(row=0, column=3)
        
        # 日志区域
        log_frame = ttk.LabelFrame(main_frame, text="通信日志", padding="10")
        log_frame.grid(row=4, column=0, sticky=(tk.W, tk.E, tk.N, tk.S), pady=(0, 10))
        
        self.log_text = tk.Text(log_frame, height=8, width=70)
        self.log_text.grid(row=0, column=0, sticky=(tk.W, tk.E, tk.N, tk.S))
        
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
    
    def toggle_connection(self):
        """连接/断开连接"""
        if self.controller and self.controller.connected:
            self.disconnect()
        else:
            self.connect()
    
    def connect(self):
        """连接光谱仪"""
        port = self.port_var.get()
        if not port:
            messagebox.showerror("错误", "请选择串口")
            return
        
        self.controller = SpectrometerController(port)
        
        if self.controller.connect():
            self.connect_button.config(text="断开连接")
            self.set_control_buttons_state(tk.NORMAL)
            self.log_message(f"已连接到串口: {port}")
            
            # 启动状态更新线程
            self.running = True
            self.update_thread = threading.Thread(target=self.update_status, daemon=True)
            self.update_thread.start()
            
            # 读取初始波长值
            self.read_wavelengths()
        else:
            messagebox.showerror("错误", f"无法连接到串口: {port}")
    
    def disconnect(self):
        """断开连接"""
        if self.controller:
            self.running = False
            if self.update_thread:
                self.update_thread.join(timeout=2)
            
            self.controller.disconnect()
            self.controller = None
        
        self.connect_button.config(text="连接")
        self.set_control_buttons_state(tk.DISABLED)
        self.log_message("已断开连接")
    
    def set_control_buttons_state(self, state):
        """设置控制按钮状态"""
        self.lamp_on_button.config(state=state)
        self.lamp_off_button.config(state=state)
        self.set_wavelength1_button.config(state=state)
        self.set_wavelength2_button.config(state=state)
        self.init_button.config(state=state)
        self.zero_button.config(state=state)
    
    def log_message(self, message):
        """记录日志信息"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        log_entry = f"[{timestamp}] {message}\n"
        
        self.log_text.insert(tk.END, log_entry)
        self.log_text.see(tk.END)
        
        # 更新状态显示
        self.status_text.delete(1.0, tk.END)
        self.status_text.insert(1.0, message)
    
    def read_wavelengths(self):
        """读取波长值"""
        if not self.controller or not self.controller.connected:
            return
        
        try:
            # 读取波长1
            wavelength1 = self.controller.read_wavelength1()
            if wavelength1 is not None:
                self.wavelength1_var.set(str(wavelength1))
            
            # 读取波长2
            wavelength2 = self.controller.read_wavelength2()
            if wavelength2 is not None:
                self.wavelength2_var.set(str(wavelength2))
                self.controller.is_dual_wavelength = (wavelength2 != 0)
        except Exception as e:
            self.log_message(f"读取波长失败: {e}")
    
    def set_wavelength(self, channel):
        """设置波长"""
        if not self.controller or not self.controller.connected:
            return
        
        try:
            if channel == 1:
                wavelength = int(self.wavelength1_var.get())
                if wavelength < 190 or wavelength > 700:
                    messagebox.showerror("错误", "波长1范围应为190-700 nm")
                    return
                
                if self.controller.set_wavelength1(wavelength):
                    self.log_message(f"波长1已设置为 {wavelength} nm")
                else:
                    messagebox.showerror("错误", "设置波长1失败")
            
            elif channel == 2:
                wavelength = int(self.wavelength2_var.get())
                if wavelength != 0 and (wavelength < 190 or wavelength > 700):
                    messagebox.showerror("错误", "波长2范围应为0或190-700 nm")
                    return
                
                if self.controller.set_wavelength2(wavelength):
                    mode = "双波长" if wavelength != 0 else "单波长"
                    self.log_message(f"波长2已设置为 {wavelength} nm ({mode}模式)")
                else:
                    messagebox.showerror("错误", "设置波长2失败")
        except ValueError:
            messagebox.showerror("错误", "请输入有效的波长值")
    
    def turn_on_lamp(self):
        """开启灯"""
        if not self.controller or not self.controller.connected:
            return
        
        if self.controller.turn_on_lamp():
            self.log_message("光源已开启")
        else:
            messagebox.showerror("错误", "开启光源失败")
    
    def turn_off_lamp(self):
        """关闭灯"""
        if not self.controller or not self.controller.connected:
            return
        
        if self.controller.turn_off_lamp():
            self.log_message("光源已关闭")
        else:
            messagebox.showerror("错误", "关闭光源失败")
    
    def initialize_wavelength(self):
        """波长初始化"""
        if not self.controller or not self.controller.connected:
            return
        
        if self.controller.initialize_wavelength():
            self.log_message("波长初始化完成")
        else:
            messagebox.showerror("错误", "波长初始化失败")
    
    def zero_absorbance(self):
        """吸光度调零"""
        if not self.controller or not self.controller.connected:
            return
        
        if self.controller.zero_absorbance():
            self.log_message("吸光度调零完成")
        else:
            messagebox.showerror("错误", "吸光度调零失败")
    
    def update_status(self):
        """更新状态信息"""
        lamp_update_interval = 4.35  # 灯状态更新间隔
        absorbance_update_interval = 0.93  # 吸光度更新间隔
        
        last_lamp_update = 0
        last_absorbance_update = 0
        
        while self.running and self.controller and self.controller.connected:
            current_time = time.time()
            
            # 更新灯状态
            if current_time - last_lamp_update >= lamp_update_interval:
                try:
                    status = self.controller.read_lamp_status()
                    if status is not None:
                        self.lamp_status_var.set("开启" if status else "关闭")
                except Exception as e:
                    print(f"更新灯状态失败: {e}")
                
                last_lamp_update = current_time
            
            # 更新吸光度
            if current_time - last_absorbance_update >= absorbance_update_interval:
                try:
                    # 读取波长1吸光度
                    absorbance1 = self.controller.read_absorbance1()
                    if absorbance1 is not None:
                        self.absorbance1_var.set(f"{absorbance1:.5f}")
                    
                    # 如果是双波长模式，读取波长2吸光度
                    if self.controller.is_dual_wavelength:
                        absorbance2 = self.controller.read_absorbance2()
                        if absorbance2 is not None:
                            self.absorbance2_var.set(f"{absorbance2:.5f}")
                    else:
                        self.absorbance2_var.set("N/A")
                except Exception as e:
                    print(f"更新吸光度失败: {e}")
                
                last_absorbance_update = current_time
            
            time.sleep(0.1)  # 降低CPU使用率
    
    def on_closing(self):
        """窗口关闭事件处理"""
        self.running = False
        if self.controller:
            self.controller.disconnect()
        self.root.destroy()

# 主程序入口
if __name__ == "__main__":
    root = tk.Tk()
    app = SpectrometerGUI(root)
    
    # 设置窗口关闭事件
    root.protocol("WM_DELETE_WINDOW", app.on_closing)
    
    # 运行主循环
    root.mainloop()