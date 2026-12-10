#!/usr/bin/env python3
"""Safe AST-based numeric evaluator for numeric_choice questions and practice solutions."""

import ast
import math
import operator

_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCS = {
    'sqrt': math.sqrt,
    'exp': math.exp,
    'log': math.log,
    'log10': math.log10,
    'abs': abs,
    'round': round,
    'min': min,
    'max': max,
    'pow': pow,
}

_CONSTANTS = {
    'pi': math.pi,
    'e': math.e,
}


class UnsafeExpressionError(ValueError):
    """Raised when an expression uses disallowed syntax, unknown names, or invalid arithmetic."""


def _validate_params(params):
    if params is None:
        return {}
    if not isinstance(params, dict):
        raise UnsafeExpressionError('params 必须是对象')
    clean = {}
    for k, v in params.items():
        if not isinstance(k, str) or not k.isidentifier():
            raise UnsafeExpressionError(f'非法变量名: {k!r}')
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise UnsafeExpressionError(f'变量 {k} 的值必须是有限数字')
        clean[k] = float(v)
    return clean


def _eval_node(node, env):
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise UnsafeExpressionError(f'不允许的常量类型: {type(node.value).__name__}')
        val = float(node.value)
        if not math.isfinite(val):
            raise UnsafeExpressionError('常量必须是有限数字')
        return val
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        if node.id in _CONSTANTS:
            return _CONSTANTS[node.id]
        raise UnsafeExpressionError(f'未知变量: {node.id}')
    if isinstance(node, ast.UnaryOp):
        op = _UNARY_OPS.get(type(node.op))
        if op is None:
            raise UnsafeExpressionError(f'不允许的一元运算符: {type(node.op).__name__}')
        return op(_eval_node(node.operand, env))
    if isinstance(node, ast.BinOp):
        op = _BIN_OPS.get(type(node.op))
        if op is None:
            raise UnsafeExpressionError(f'不允许的二元运算符: {type(node.op).__name__}')
        left = _eval_node(node.left, env)
        right = _eval_node(node.right, env)
        if isinstance(node.op, ast.Pow) and abs(right) > 100:
            raise UnsafeExpressionError('幂指数绝对值过大')
        try:
            res = op(left, right)
        except (ZeroDivisionError, OverflowError, ValueError) as exc:
            raise UnsafeExpressionError(f'算术求值失败: {exc}') from exc
        if isinstance(res, complex) or not math.isfinite(res):
            raise UnsafeExpressionError('求值结果不是有限实数')
        return float(res)
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
            raise UnsafeExpressionError('只允许调用白名单数学函数')
        if node.keywords:
            raise UnsafeExpressionError('不允许使用关键字参数')
        fn = _SAFE_FUNCS[node.func.id]
        args = [_eval_node(arg, env) for arg in node.args]
        try:
            res = fn(*args)
        except (TypeError, ValueError, OverflowError) as exc:
            raise UnsafeExpressionError(f'函数调用失败: {exc}') from exc
        if isinstance(res, complex) or not math.isfinite(res):
            raise UnsafeExpressionError('函数结果不是有限实数')
        return float(res)
    raise UnsafeExpressionError(f'不允许的表达式节点: {type(node).__name__}')


def eval_expr(expr, params=None):
    """Evaluate a restricted math expression safely and return a finite float."""
    if not isinstance(expr, str) or not expr.strip():
        raise UnsafeExpressionError('表达式必须是非空字符串')
    if len(expr) > 500:
        raise UnsafeExpressionError('表达式过长')
    env = _validate_params(params)
    try:
        tree = ast.parse(expr.strip(), mode='eval')
    except SyntaxError as exc:
        raise UnsafeExpressionError(f'表达式语法错误: {exc}') from exc
    result = _eval_node(tree, env)
    if not math.isfinite(result):
        raise UnsafeExpressionError('结果不是有限实数')
    return result


def round_numeric(value, digits=2):
    """Round value cleanly without -0.0."""
    if type(digits) is not int or digits < 0 or digits > 12:
        raise UnsafeExpressionError('round 位数必须是 0 至 12 的整数')
    rounded = round(float(value), digits)
    if rounded == 0:
        rounded = 0.0
    return rounded


def format_numeric(value, digits=2, unit=''):
    """Format a rounded numeric answer with an optional unit."""
    rounded = round_numeric(value, digits)
    text = str(int(rounded)) if digits == 0 else f'{rounded:.{digits}f}'
    unit_clean = (unit or '').strip()
    if not unit_clean or unit_clean == '无量纲':
        return text
    if unit_clean.startswith(('%', '°', '℃', '℉', '‰')):
        return text + unit_clean
    return f'{text} {unit_clean}'
