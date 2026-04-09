import numpy as np
import pandas as pd
from typing import Dict, List, Tuple, Optional, Union
from dataclasses import dataclass
from enum import Enum
import warnings
warnings.filterwarnings('ignore')

# 贝叶斯优化相关库
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.gaussian_process.kernels import Matern, RBF, ConstantKernel
from scipy.stats import norm
from scipy.optimize import minimize

class OptimizationMode(Enum):
    """优化模式枚举"""
    ABSORBANCE = "absolute_absorbance"  # 绝对吸光度优化
    EFFICIENCY = "reaction_efficiency"  # 反应产出效率优化
    CONVERSION = "conversion_efficiency"  # 转化效率优化（新增）

@dataclass
class OptimizationBounds:
    """优化变量边界设置"""
    flow1_min: float = 0.005
    flow1_max: float = 9.990
    flow2_min: float = 0.005
    flow2_max: float = 9.990
    temp_min: float = 0.0
    temp_max: float = 80.0
    
    def validate(self):
        """验证边界设置的合理性"""
        assert self.flow1_min >= 0, "泵1流速下限不能为负"
        assert self.flow2_min >= 0, "泵2流速下限不能为负"
        assert self.temp_min >= 0, "温度下限不能为负"
        assert self.flow1_max > self.flow1_min, "泵1流速上限必须大于下限"
        assert self.flow2_max > self.flow2_min, "泵2流速上限必须大于下限"
        assert self.temp_max > self.temp_min, "温度上限必须大于下限"
        assert self.flow1_max <= 9.990, "泵1流速上限不能超过9.990"
        assert self.flow2_max <= 9.990, "泵2流速上限不能超过9.990"
        assert self.temp_max <= 140, "温度上限不能超过140°C（安全限制）"
        
        return self

class BayesianOptimizer:
    """贝叶斯优化器"""
    
    def __init__(self, 
                 bounds: OptimizationBounds,
                 mode: OptimizationMode = OptimizationMode.ABSORBANCE,
                 acquisition_function: str = 'ei',
                 random_state: int = 42):
        """
        初始化贝叶斯优化器
        
        参数:
            bounds: 优化变量边界
            mode: 优化模式
            acquisition_function: 采集函数 ('ei': 期望改进, 'ucb': 上置信边界)
            random_state: 随机种子
        """
        self.bounds = bounds.validate()
        self.mode = mode
        self.acquisition_function = acquisition_function
        self.random_state = random_state
        self.gp = None
        self.X_scaled = None
        self.y = None
        
        # 定义高斯过程回归器
        kernel = ConstantKernel(1.0, (1e-3, 1e3)) * Matern(
            length_scale=[1.0, 1.0, 1.0], 
            length_scale_bounds=(1e-2, 1e2),
            nu=2.5
        )
        
        self.gp = GaussianProcessRegressor(
            kernel=kernel,
            n_restarts_optimizer=10,
            random_state=random_state
        )
    
    def _scale_features(self, X: np.ndarray) -> np.ndarray:
        """将特征缩放到[0, 1]范围"""
        X_scaled = X.copy()
        
        # 泵1流速归一化
        X_scaled[:, 0] = (X[:, 0] - self.bounds.flow1_min) / (self.bounds.flow1_max - self.bounds.flow1_min)
        
        # 泵2流速归一化
        X_scaled[:, 1] = (X[:, 1] - self.bounds.flow2_min) / (self.bounds.flow2_max - self.bounds.flow2_min)
        
        # 温度归一化
        X_scaled[:, 2] = (X[:, 2] - self.bounds.temp_min) / (self.bounds.temp_max - self.bounds.temp_min)
        
        return X_scaled
    
    def _unscale_features(self, X_scaled: np.ndarray) -> np.ndarray:
        """将特征从[0, 1]范围还原"""
        X = X_scaled.copy()
        
        # 泵1流速还原
        X[:, 0] = X[:, 0] * (self.bounds.flow1_max - self.bounds.flow1_min) + self.bounds.flow1_min
        
        # 泵2流速还原
        X[:, 1] = X[:, 1] * (self.bounds.flow2_max - self.bounds.flow2_min) + self.bounds.flow2_min
        
        # 温度还原
        X[:, 2] = X[:, 2] * (self.bounds.temp_max - self.bounds.temp_min) + self.bounds.temp_min
        
        return X
    
    def _calculate_target(self, 
                         absorbance: np.ndarray, 
                         flow1: np.ndarray, 
                         flow2: np.ndarray) -> np.ndarray:
        """根据优化模式计算目标值"""
        if self.mode == OptimizationMode.ABSORBANCE:
            return absorbance
        elif self.mode == OptimizationMode.EFFICIENCY:
            # 反应效率 = 吸光度 × (泵1流速 + 泵2流速)
            return absorbance * (flow1 + flow2)
        elif self.mode == OptimizationMode.CONVERSION:
            # 转化效率 = 吸光度 × (泵1流速 + 泵2流速) ÷ 泵1流速
            # 注意：需要避免除零错误
            with np.errstate(divide='ignore', invalid='ignore'):
                conversion = absorbance * (flow1 + flow2) / flow1
                # 将无穷大或NaN替换为0（当flow1为0时）
                conversion = np.nan_to_num(conversion, nan=0.0, posinf=0.0, neginf=0.0)
            return conversion
        else:
            raise ValueError(f"未知的优化模式: {self.mode}")
    
    def fit(self, data: pd.DataFrame):
        """
        使用历史数据训练贝叶斯优化模型
        
        参数:
            data: 包含以下列的DataFrame:
                - flow1: 泵1流速
                - flow2: 泵2流速
                - temperature: 温度
                - absorbance: UV吸光度
        """
        # 提取特征和目标
        X = data[['flow1', 'flow2', 'temperature']].values
        absorbance = data['absorbance'].values
        
        # 根据优化模式计算目标值
        y = self._calculate_target(absorbance, X[:, 0], X[:, 1])
        
        # 特征归一化
        X_scaled = self._scale_features(X)
        
        # 训练高斯过程模型
        self.gp.fit(X_scaled, y)
        self.X_scaled = X_scaled
        self.y = y
        
        return self
    
    def _expected_improvement(self, X_scaled: np.ndarray, xi: float = 0.01) -> np.ndarray:
        """计算期望改进(EI)"""
        mu, sigma = self.gp.predict(X_scaled, return_std=True)
        
        # 避免sigma为0
        sigma = np.maximum(sigma, 1e-6)
        
        # 当前最佳值
        y_best = np.max(self.y)
        
        # 计算改进
        improvement = mu - y_best - xi
        Z = improvement / sigma
        
        ei = improvement * norm.cdf(Z) + sigma * norm.pdf(Z)
        ei[sigma == 0] = 0
        
        return ei
    
    def _upper_confidence_bound(self, X_scaled: np.ndarray, kappa: float = 2.576) -> np.ndarray:
        """计算上置信边界(UCB)"""
        mu, sigma = self.gp.predict(X_scaled, return_std=True)
        return mu + kappa * sigma
    
    def _acquisition(self, X_scaled: np.ndarray) -> np.ndarray:
        """计算采集函数值"""
        if self.acquisition_function == 'ei':
            return self._expected_improvement(X_scaled)
        elif self.acquisition_function == 'ucb':
            return self._upper_confidence_bound(X_scaled)
        else:
            raise ValueError(f"未知的采集函数: {self.acquisition_function}")
    
    def _acquisition_wrapper(self, x_scaled: np.ndarray) -> float:
        """采集函数的包装器，用于优化"""
        x_scaled = x_scaled.reshape(1, -1)
        return -self._acquisition(x_scaled)[0]
    
    def suggest_next_point(self, 
                          n_restarts: int = 25,
                          method: str = 'L-BFGS-B') -> Dict[str, float]:
        """
        推荐下一个实验条件
        
        参数:
            n_restarts: 优化重启次数
            method: 优化方法
            
        返回:
            包含推荐条件的字典
        """
        if self.gp is None or self.X_scaled is None:
            raise ValueError("请先使用fit()方法训练模型")
        
        best_x_scaled = None
        best_acq_value = -np.inf
        
        # 定义边界（归一化后的[0, 1]）
        bounds_scaled = [(0, 1), (0, 1), (0, 1)]
        
        # 多起点优化
        for _ in range(n_restarts):
            # 随机起点
            x0 = np.random.uniform(0, 1, 3)
            
            # 优化采集函数
            result = minimize(
                self._acquisition_wrapper,
                x0=x0,
                bounds=bounds_scaled,
                method=method
            )
            
            # 计算采集函数值
            acq_value = -result.fun
            
            if acq_value > best_acq_value:
                best_acq_value = acq_value
                best_x_scaled = result.x
        
        # 将归一化坐标还原为实际值
        best_x = self._unscale_features(best_x_scaled.reshape(1, -1))[0]
        
        # 预测目标值
        mu, sigma = self.gp.predict(best_x_scaled.reshape(1, -1), return_std=True)
        
        return {
            'flow1': float(best_x[0]),
            'flow2': float(best_x[1]),
            'temperature': float(best_x[2]),
            'expected_value': float(mu[0]),
            'uncertainty': float(sigma[0]),
            'acquisition_value': float(best_acq_value)
        }
    
    def predict(self, conditions: Dict[str, float]) -> Dict[str, float]:
        """
        预测给定条件的响应
        
        参数:
            conditions: 包含条件的字典
            
        返回:
            包含预测结果的字典
        """
        if self.gp is None:
            raise ValueError("请先使用fit()方法训练模型")
        
        # 准备输入数据
        X = np.array([[conditions['flow1'], conditions['flow2'], conditions['temperature']]])
        X_scaled = self._scale_features(X)
        
        # 预测
        mu, sigma = self.gp.predict(X_scaled, return_std=True)
        
        return {
            'predicted_value': float(mu[0]),
            'uncertainty': float(sigma[0]),
            'confidence_interval': [
                float(mu[0] - 1.96 * sigma[0]),
                float(mu[0] + 1.96 * sigma[0])
            ]
        }

class FlowReactionOptimizerAPI:
    """流动化学反应优化API"""
    
    def __init__(self):
        self.optimizer = None
        self.history_data = None
        self.bounds = None
        self.mode = None
    
    def load_data(self, csv_path: str) -> pd.DataFrame:
        """
        加载CSV数据
        
        参数:
            csv_path: CSV文件路径
            
        返回:
            加载的DataFrame
        """
        try:
            data = pd.read_csv(csv_path)
            
            # 验证必需的列
            required_columns = ['flow1', 'flow2', 'temperature', 'absorbance']
            missing_columns = [col for col in required_columns if col not in data.columns]
            
            if missing_columns:
                raise ValueError(f"CSV文件缺少必需的列: {missing_columns}")
            
            # 验证数据类型
            for col in required_columns:
                if not pd.api.types.is_numeric_dtype(data[col]):
                    raise ValueError(f"列 '{col}' 必须为数值类型")
            
            # 验证数据范围
            if (data['flow1'] < 0).any() or (data['flow2'] < 0).any():
                raise ValueError("流速不能为负值")
            
            if (data['temperature'] < 0).any():
                raise ValueError("温度不能为负值")
            
            if (data['absorbance'] < 0).any():
                warnings.warn("吸光度包含负值，这可能表示测量异常")
            
            self.history_data = data
            return data
            
        except Exception as e:
            raise ValueError(f"加载CSV文件失败: {str(e)}")
    
    def initialize_optimizer(self,
                           bounds: Optional[Dict[str, float]] = None,
                           mode: str = "absolute_absorbance",
                           acquisition_function: str = 'ei') -> None:
        """
        初始化优化器
        
        参数:
            bounds: 边界设置字典，包含:
                - flow1_min, flow1_max
                - flow2_min, flow2_max
                - temp_min, temp_max
            mode: 优化模式 ('absolute_absorbance', 'reaction_efficiency', 或 'conversion_efficiency')
            acquisition_function: 采集函数 ('ei' 或 'ucb')
        """
        # 设置默认边界
        if bounds is None:
            bounds = {
                'flow1_min': 0.005,
                'flow1_max': 9.990,
                'flow2_min': 0.005,
                'flow2_max': 9.990,
                'temp_min': 0.0,
                'temp_max': 80.0
            }
        
        # 创建边界对象
        self.bounds = OptimizationBounds(
            flow1_min=bounds.get('flow1_min', 0.005),
            flow1_max=bounds.get('flow1_max', 9.990),
            flow2_min=bounds.get('flow2_min', 0.005),
            flow2_max=bounds.get('flow2_max', 9.990),
            temp_min=bounds.get('temp_min', 0.0),
            temp_max=bounds.get('temp_max', 80.0)
        )
        
        # 设置优化模式
        if mode == "absolute_absorbance":
            self.mode = OptimizationMode.ABSORBANCE
        elif mode == "reaction_efficiency":
            self.mode = OptimizationMode.EFFICIENCY
        elif mode == "conversion_efficiency":
            self.mode = OptimizationMode.CONVERSION
        else:
            raise ValueError(f"未知的优化模式: {mode}. 支持的模式: 'absolute_absorbance', 'reaction_efficiency', 'conversion_efficiency'")
        
        # 创建优化器
        self.optimizer = BayesianOptimizer(
            bounds=self.bounds,
            mode=self.mode,
            acquisition_function=acquisition_function,
            random_state=42
        )
    
    def optimize(self,
                 csv_path: str,
                 bounds: Optional[Dict[str, float]] = None,
                 mode: str = "absolute_absorbance",
                 acquisition_function: str = 'ei',
                 n_restarts: int = 25) -> Dict[str, Union[float, Dict]]:
        """
        执行贝叶斯优化并推荐下一个实验条件
        
        参数:
            csv_path: 历史数据CSV文件路径
            bounds: 边界设置
            mode: 优化模式 ('absolute_absorbance', 'reaction_efficiency', 或 'conversion_efficiency')
            acquisition_function: 采集函数
            n_restarts: 优化重启次数
            
        返回:
            包含优化结果的字典
        """
        try:
            # 1. 加载数据
            data = self.load_data(csv_path)
            
            # 2. 初始化优化器
            self.initialize_optimizer(bounds, mode, acquisition_function)
            
            # 3. 训练模型
            self.optimizer.fit(data)
            
            # 4. 推荐下一个实验条件
            recommendation = self.optimizer.suggest_next_point(n_restarts=n_restarts)
            
            # 5. 准备返回结果
            result = {
                'status': 'success',
                'recommendation': recommendation,
                'optimization_mode': mode,
                'bounds': {
                    'flow1': [self.bounds.flow1_min, self.bounds.flow1_max],
                    'flow2': [self.bounds.flow2_min, self.bounds.flow2_max],
                    'temperature': [self.bounds.temp_min, self.bounds.temp_max]
                },
                'data_summary': {
                    'n_samples': len(data),
                    'flow1_range': [float(data['flow1'].min()), float(data['flow1'].max())],
                    'flow2_range': [float(data['flow2'].min()), float(data['flow2'].max())],
                    'temperature_range': [float(data['temperature'].min()), float(data['temperature'].max())],
                    'absorbance_range': [float(data['absorbance'].min()), float(data['absorbance'].max())]
                }
            }
            
            # 6. 根据优化模式计算历史最佳条件
            if mode == "absolute_absorbance":
                best_idx = data['absorbance'].idxmax()
                result['historical_best'] = {
                    'flow1': float(data.loc[best_idx, 'flow1']),
                    'flow2': float(data.loc[best_idx, 'flow2']),
                    'temperature': float(data.loc[best_idx, 'temperature']),
                    'absorbance': float(data.loc[best_idx, 'absorbance'])
                }
            elif mode == "reaction_efficiency":
                efficiency = data['absorbance'] * (data['flow1'] + data['flow2'])
                best_idx = efficiency.idxmax()
                result['historical_best'] = {
                    'flow1': float(data.loc[best_idx, 'flow1']),
                    'flow2': float(data.loc[best_idx, 'flow2']),
                    'temperature': float(data.loc[best_idx, 'temperature']),
                    'absorbance': float(data.loc[best_idx, 'absorbance']),
                    'efficiency': float(efficiency[best_idx])
                }
            elif mode == "conversion_efficiency":
                # 转化效率 = 吸光度 × (泵1流速 + 泵2流速) ÷ 泵1流速
                conversion = data['absorbance'] * (data['flow1'] + data['flow2']) / data['flow1']
                best_idx = conversion.idxmax()
                result['historical_best'] = {
                    'flow1': float(data.loc[best_idx, 'flow1']),
                    'flow2': float(data.loc[best_idx, 'flow2']),
                    'temperature': float(data.loc[best_idx, 'temperature']),
                    'absorbance': float(data.loc[best_idx, 'absorbance']),
                    'conversion_efficiency': float(conversion[best_idx])
                }
            
            return result
            
        except Exception as e:
            return {
                'status': 'error',
                'message': str(e)
            }
    
    def predict_conditions(self, conditions: Dict[str, float]) -> Dict[str, Union[float, List]]:
        """
        预测给定条件的响应
        
        参数:
            conditions: 包含条件的字典，必须包含:
                - flow1: 泵1流速
                - flow2: 泵2流速
                - temperature: 温度
        
        返回:
            包含预测结果的字典
        """
        if self.optimizer is None:
            return {
                'status': 'error',
                'message': '请先初始化优化器并训练模型'
            }
        
        try:
            # 验证输入条件
            required_keys = ['flow1', 'flow2', 'temperature']
            missing_keys = [key for key in required_keys if key not in conditions]
            
            if missing_keys:
                return {
                    'status': 'error',
                    'message': f'缺少必需的参数: {missing_keys}'
                }
            
            # 验证条件是否在边界内
            if not (self.bounds.flow1_min <= conditions['flow1'] <= self.bounds.flow1_max):
                return {
                    'status': 'error',
                    'message': f'泵1流速必须在 {self.bounds.flow1_min} 到 {self.bounds.flow1_max} 之间'
                }
            
            if not (self.bounds.flow2_min <= conditions['flow2'] <= self.bounds.flow2_max):
                return {
                    'status': 'error',
                    'message': f'泵2流速必须在 {self.bounds.flow2_min} 到 {self.bounds.flow2_max} 之间'
                }
            
            if not (self.bounds.temp_min <= conditions['temperature'] <= self.bounds.temp_max):
                return {
                    'status': 'error',
                    'message': f'温度必须在 {self.bounds.temp_min} 到 {self.bounds.temp_max} 之间'
                }
            
            # 进行预测
            prediction = self.optimizer.predict(conditions)
            
            return {
                'status': 'success',
                'prediction': prediction,
                'conditions': conditions
            }
            
        except Exception as e:
            return {
                'status': 'error',
                'message': str(e)
            }
    
    def generate_initial_design(self,
                               n_points: int = 10,
                               design_type: str = 'latin_hypercube') -> pd.DataFrame:
        """
        生成初始实验设计
        
        参数:
            n_points: 实验点数
            design_type: 设计类型 ('latin_hypercube' 或 'random')
            
        返回:
            包含实验设计的DataFrame
        """
        if self.bounds is None:
            # 使用默认边界
            self.bounds = OptimizationBounds()
        
        np.random.seed(42)
        
        if design_type == 'latin_hypercube':
            # 拉丁超立方采样
            samples = np.zeros((n_points, 3))
            
            for i in range(3):
                perm = np.random.permutation(n_points)
                samples[:, i] = (perm + np.random.random(n_points)) / n_points
            
        elif design_type == 'random':
            # 随机采样
            samples = np.random.random((n_points, 3))
        
        else:
            raise ValueError(f"未知的设计类型: {design_type}")
        
        # 将采样点转换为实际值
        flow1 = samples[:, 0] * (self.bounds.flow1_max - self.bounds.flow1_min) + self.bounds.flow1_min
        flow2 = samples[:, 1] * (self.bounds.flow2_max - self.bounds.flow2_min) + self.bounds.flow2_min
        temperature = samples[:, 2] * (self.bounds.temp_max - self.bounds.temp_min) + self.bounds.temp_min
        
        # 创建DataFrame
        design_df = pd.DataFrame({
            'flow1': flow1,
            'flow2': flow2,
            'temperature': temperature,
            'absorbance': np.nan  # 留空供实验填写
        })
        
        # 格式化数值
        design_df['flow1'] = design_df['flow1'].round(3)
        design_df['flow2'] = design_df['flow2'].round(3)
        design_df['temperature'] = design_df['temperature'].round(1)
        
        return design_df

# ========== API使用示例 ==========

def main():
    """API使用示例"""
    
    # 创建API实例
    api = FlowReactionOptimizerAPI()
    
    # 示例1: 生成初始实验设计
    print("=" * 50)
    print("示例1: 生成初始实验设计")
    print("=" * 50)
    
    initial_design = api.generate_initial_design(n_points=5, design_type='latin_hypercube')
    print("初始实验设计:")
    print(initial_design)
    print()
    
    # 保存初始设计到CSV
    initial_design.to_csv('initial_experiment_design.csv', index=False)
    print("初始设计已保存到 'initial_experiment_design.csv'")
    print()
    
    # 示例2: 假设我们已经有一些实验数据
    print("=" * 50)
    print("示例2: 使用历史数据进行优化")
    print("=" * 50)
    
    # 创建示例数据
    np.random.seed(42)
    n_samples = 15
    
    example_data = pd.DataFrame({
        'flow1': np.random.uniform(0.005, 5.0, n_samples),
        'flow2': np.random.uniform(0.005, 5.0, n_samples),
        'temperature': np.random.uniform(20, 60, n_samples),
        'absorbance': np.random.uniform(0.1, 2.0, n_samples)
    })
    
    # 添加一些模式
    example_data.loc[5:10, 'absorbance'] = np.random.uniform(1.5, 2.5, 6)
    
    # 保存示例数据
    example_data.to_csv('example_experiment_data.csv', index=False)
    print("示例数据已保存到 'example_experiment_data.csv'")
    print()
    
    # 示例3: 绝对吸光度优化
    print("=" * 50)
    print("示例3: 绝对吸光度优化")
    print("=" * 50)
    
    result = api.optimize(
        csv_path='example_experiment_data.csv',
        bounds={
            'flow1_min': 0.005,
            'flow1_max': 9.990,
            'flow2_min': 0.005,
            'flow2_max': 9.990,
            'temp_min': 20.0,
            'temp_max': 70.0
        },
        mode='absolute_absorbance',
        acquisition_function='ei'
    )
    
    if result['status'] == 'success':
        print("优化成功!")
        print(f"优化模式: {result['optimization_mode']}")
        print("\n推荐的下一个实验条件:")
        rec = result['recommendation']
        print(f"  泵1流速: {rec['flow1']:.3f} mL/min")
        print(f"  泵2流速: {rec['flow2']:.3f} mL/min")
        print(f"  温度: {rec['temperature']:.1f} °C")
        print(f"  预期值: {rec['expected_value']:.4f}")
        print(f"  不确定性: {rec['uncertainty']:.4f}")
        
        print("\n历史最佳条件:")
        hist_best = result['historical_best']
        print(f"  泵1流速: {hist_best['flow1']:.3f} mL/min")
        print(f"  泵2流速: {hist_best['flow2']:.3f} mL/min")
        print(f"  温度: {hist_best['temperature']:.1f} °C")
        print(f"  吸光度: {hist_best['absorbance']:.4f}")
    else:
        print(f"优化失败: {result['message']}")
    
    print()
    
    # 示例4: 反应产出效率优化
    print("=" * 50)
    print("示例4: 反应产出效率优化")
    print("=" * 50)
    
    result = api.optimize(
        csv_path='example_experiment_data.csv',
        bounds={
            'flow1_min': 0.005,
            'flow1_max': 9.990,
            'flow2_min': 0.005,
            'flow2_max': 9.990,
            'temp_min': 20.0,
            'temp_max': 70.0
        },
        mode='reaction_efficiency',
        acquisition_function='ei'
    )
    
    if result['status'] == 'success':
        print("优化成功!")
        print(f"优化模式: {result['optimization_mode']}")
        print("\n推荐的下一个实验条件:")
        rec = result['recommendation']
        print(f"  泵1流速: {rec['flow1']:.3f} mL/min")
        print(f"  泵2流速: {rec['flow2']:.3f} mL/min")
        print(f"  温度: {rec['temperature']:.1f} °C")
        print(f"  预期效率值: {rec['expected_value']:.4f}")
        print(f"  不确定性: {rec['uncertainty']:.4f}")
        
        print("\n历史最佳条件:")
        hist_best = result['historical_best']
        print(f"  泵1流速: {hist_best['flow1']:.3f} mL/min")
        print(f"  泵2流速: {hist_best['flow2']:.3f} mL/min")
        print(f"  温度: {hist_best['temperature']:.1f} °C")
        print(f"  吸光度: {hist_best['absorbance']:.4f}")
        print(f"  反应效率: {hist_best['efficiency']:.4f}")
    else:
        print(f"优化失败: {result['message']}")
    
    print()
    
    # 示例5: 转化效率优化（新增）
    print("=" * 50)
    print("示例5: 转化效率优化（新增）")
    print("=" * 50)
    
    result = api.optimize(
        csv_path='example_experiment_data.csv',
        bounds={
            'flow1_min': 0.005,
            'flow1_max': 9.990,
            'flow2_min': 0.005,
            'flow2_max': 9.990,
            'temp_min': 20.0,
            'temp_max': 70.0
        },
        mode='conversion_efficiency',
        acquisition_function='ei'
    )
    
    if result['status'] == 'success':
        print("优化成功!")
        print(f"优化模式: {result['optimization_mode']}")
        print("\n推荐的下一个实验条件:")
        rec = result['recommendation']
        print(f"  泵1流速: {rec['flow1']:.3f} mL/min")
        print(f"  泵2流速: {rec['flow2']:.3f} mL/min")
        print(f"  温度: {rec['temperature']:.1f} °C")
        print(f"  预期转化效率值: {rec['expected_value']:.4f}")
        print(f"  不确定性: {rec['uncertainty']:.4f}")
        
        print("\n历史最佳条件:")
        hist_best = result['historical_best']
        print(f"  泵1流速: {hist_best['flow1']:.3f} mL/min")
        print(f"  泵2流速: {hist_best['flow2']:.3f} mL/min")
        print(f"  温度: {hist_best['temperature']:.1f} °C")
        print(f"  吸光度: {hist_best['absorbance']:.4f}")
        print(f"  转化效率: {hist_best['conversion_efficiency']:.4f}")
    else:
        print(f"优化失败: {result['message']}")
    
    print()
    
    # 示例6: 预测特定条件的响应
    print("=" * 50)
    print("示例6: 预测特定条件的响应")
    print("=" * 50)
    
    # 使用之前训练的模型进行预测（最后一次优化使用的是conversion_efficiency模式）
    test_conditions = {
        'flow1': 2.5,
        'flow2': 2.5,
        'temperature': 45.0
    }
    
    prediction = api.predict_conditions(test_conditions)
    
    if prediction['status'] == 'success':
        print(f"测试条件:")
        print(f"  泵1流速: {test_conditions['flow1']} mL/min")
        print(f"  泵2流速: {test_conditions['flow2']} mL/min")
        print(f"  温度: {test_conditions['temperature']} °C")
        
        pred = prediction['prediction']
        print(f"\n预测结果:")
        print(f"  预测值: {pred['predicted_value']:.4f}")
        print(f"  不确定性: {pred['uncertainty']:.4f}")
        print(f"  95%置信区间: [{pred['confidence_interval'][0]:.4f}, {pred['confidence_interval'][1]:.4f}]")
    else:
        print(f"预测失败: {prediction['message']}")

# ========== Flask API 接口 ==========

from flask import Flask, request, jsonify
import json

app = Flask(__name__)
api_instance = FlowReactionOptimizerAPI()

@app.route('/api/optimize', methods=['POST'])
def api_optimize():
    """
    API端点: 执行贝叶斯优化
    
    请求参数 (JSON格式):
        - csv_data: CSV数据字符串 或 file_path: CSV文件路径
        - bounds: 边界设置 (可选)
        - mode: 优化模式 (可选, 默认 'absolute_absorbance')
               支持: 'absolute_absorbance', 'reaction_efficiency', 'conversion_efficiency'
        - acquisition_function: 采集函数 (可选, 默认 'ei')
        - n_restarts: 优化重启次数 (可选, 默认 25)
    """
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({
                'status': 'error',
                'message': '请求体必须为JSON格式'
            }), 400
        
        # 处理CSV数据
        csv_data = None
        
        if 'csv_data' in data:
            # 从字符串读取CSV
            import io
            csv_data = pd.read_csv(io.StringIO(data['csv_data']))
        elif 'file_path' in data:
            # 从文件读取CSV
            csv_data = pd.read_csv(data['file_path'])
        else:
            return jsonify({
                'status': 'error',
                'message': '必须提供csv_data或file_path参数'
            }), 400
        
        # 保存临时文件
        temp_path = 'temp_optimization_data.csv'
        csv_data.to_csv(temp_path, index=False)
        
        # 获取其他参数
        bounds = data.get('bounds')
        mode = data.get('mode', 'absolute_absorbance')
        acquisition_function = data.get('acquisition_function', 'ei')
        n_restarts = data.get('n_restarts', 25)
        
        # 执行优化
        result = api_instance.optimize(
            csv_path=temp_path,
            bounds=bounds,
            mode=mode,
            acquisition_function=acquisition_function,
            n_restarts=n_restarts
        )
        
        return jsonify(result)
        
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/predict', methods=['POST'])
def api_predict():
    """
    API端点: 预测条件响应
    
    请求参数 (JSON格式):
        - flow1: 泵1流速
        - flow2: 泵2流速
        - temperature: 温度
    """
    try:
        data = request.get_json()
        
        if not data:
            return jsonify({
                'status': 'error',
                'message': '请求体必须为JSON格式'
            }), 400
        
        # 验证必需参数
        required_params = ['flow1', 'flow2', 'temperature']
        missing_params = [p for p in required_params if p not in data]
        
        if missing_params:
            return jsonify({
                'status': 'error',
                'message': f'缺少必需参数: {missing_params}'
            }), 400
        
        # 执行预测
        result = api_instance.predict_conditions(data)
        
        return jsonify(result)
        
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/design', methods=['POST'])
def api_design():
    """
    API端点: 生成初始实验设计
    
    请求参数 (JSON格式):
        - n_points: 实验点数 (可选, 默认 10)
        - design_type: 设计类型 (可选, 'latin_hypercube' 或 'random', 默认 'latin_hypercube')
        - bounds: 边界设置 (可选)
    """
    try:
        data = request.get_json() or {}
        
        # 获取参数
        n_points = data.get('n_points', 10)
        design_type = data.get('design_type', 'latin_hypercube')
        bounds = data.get('bounds')
        
        # 设置边界
        if bounds:
            api_instance.bounds = OptimizationBounds(
                flow1_min=bounds.get('flow1_min', 0.005),
                flow1_max=bounds.get('flow1_max', 9.990),
                flow2_min=bounds.get('flow2_min', 0.005),
                flow2_max=bounds.get('flow2_max', 9.990),
                temp_min=bounds.get('temp_min', 0.0),
                temp_max=bounds.get('temp_max', 80.0)
            )
        
        # 生成设计
        design_df = api_instance.generate_initial_design(
            n_points=n_points,
            design_type=design_type
        )
        
        # 转换为JSON格式
        result = {
            'status': 'success',
            'design': design_df.to_dict('records'),
            'parameters': {
                'n_points': n_points,
                'design_type': design_type,
                'bounds': {
                    'flow1': [api_instance.bounds.flow1_min, api_instance.bounds.flow1_max],
                    'flow2': [api_instance.bounds.flow2_min, api_instance.bounds.flow2_max],
                    'temperature': [api_instance.bounds.temp_min, api_instance.bounds.temp_max]
                }
            }
        }
        
        return jsonify(result)
        
    except Exception as e:
        return jsonify({
            'status': 'error',
            'message': str(e)
        }), 500

@app.route('/api/health', methods=['GET'])
def api_health():
    """健康检查端点"""
    return jsonify({
        'status': 'healthy',
        'service': 'Flow Reaction Bayesian Optimization API',
        'version': '1.0.0'
    })

if __name__ == '__main__':
    # 运行示例
    print("流动化学反应贝叶斯优化API")
    print("=" * 50)
    print("支持的优化模式:")
    print("  1. absolute_absorbance   - 绝对吸光度优化")
    print("  2. reaction_efficiency   - 反应产出效率优化")
    print("  3. conversion_efficiency - 转化效率优化（新增）")
    print("=" * 50)
    
    # 运行示例代码
    main()
    
    print("\n" + "=" * 50)
    print("要启动Flask API服务器，请运行:")
    print("python script_name.py --api")
    print("=" * 50)
    
    # 检查是否要启动API服务器
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == '--api':
        print("\n启动Flask API服务器...")
        print("API端点:")
        print("  POST /api/optimize  - 执行贝叶斯优化")
        print("  POST /api/predict   - 预测条件响应")
        print("  POST /api/design    - 生成初始实验设计")
        print("  GET  /api/health    - 健康检查")
        print("\n优化模式说明:")
        print("  - absolute_absorbance: 最大化UV吸光度")
        print("  - reaction_efficiency: 最大化吸光度 × (流速1+流速2)")
        print("  - conversion_efficiency: 最大化吸光度 × (流速1+流速2) / 流速1")
        print("\n服务器运行在: http://127.0.0.1:5000")
        app.run(debug=True, host='0.0.0.0', port=5000)