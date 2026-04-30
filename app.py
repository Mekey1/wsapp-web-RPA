from flask import Flask, render_template, request, jsonify
import threading
import time
import os
import threading
import base64
import subprocess
import logging
import re
import requests
from flask import make_response

import sys
from flask.logging import default_handler
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
import win32gui
import win32con
from queue import Queue
from threading import Lock



# 从环境变量获取配置
FLASK_PORT = int(os.environ.get('FLASK_PORT', 5000))
WHATSAPP_PROFILE_DIR = os.environ.get('WHATSAPP_PROFILE_DIR', os.path.join(os.getcwd(), "whatsapp_chrome_profile"))
DEBUG_PORT = int(os.environ.get('DEBUG_PORT', 9222))
ENABLE_NODE_BOT = os.environ.get('ENABLE_NODE_BOT', 'false').lower() == 'true'

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('rpa_system.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)

app = Flask(__name__)
app.config['SECRET_KEY'] = 'whatsapp-rpa-secret-key-2026'
app.logger.removeHandler(default_handler)

# 禁用 Werkzeug 的访问日志
werkzeug_logger = logging.getLogger('werkzeug')
werkzeug_logger.setLevel(logging.ERROR)  # 只显示错误
werkzeug_logger.disabled = True  # 或者完全禁用

# 全局变量
driver = None
rpa_status = "未启动"
current_qr_path = None
current_task = None
system_logs = []
is_logging_in = False
login_lock = threading.Lock()
node_process = None
node_started = False
node_lock = threading.Lock()
# 任务队列相关变量
task_queue = Queue()
task_lock = Lock()
is_processing = False
current_processing_task = None
# 存储接收到的消息
received_messages = []          # 所有消息的列表
MAX_MESSAGES = 100               # 最多保留100条，避免内存溢出
# 二维码刷新相关
qr_refresh_interval = 10  # 每5秒刷新一次二维码
last_qr_refresh_time = 0
# 新增：记录当前正在聊天的联系人
current_chat_contact = None
# 用于存储已读事件
read_events = []
read_events_lock = threading.Lock()
MAX_READ_EVENTS = 200

# 创建全局 requests Session，配置连接池
import requests.adapters
session = requests.Session()
adapter = requests.adapters.HTTPAdapter(pool_connections=10, pool_maxsize=10)
session.mount('http://', adapter)
session.mount('https://', adapter)

# -------------------------------------------------------------
# 你的 RPA 功能函数（直接集成）
# -------------------------------------------------------------

def is_phone_number(text):
    """判断输入是否为手机号（简单规则：去除空格、短横线等后，以可选加号开头，后面全是数字，长度5-20）"""
    if not text:
        return False
    # 移除常见分隔符
    cleaned = re.sub(r'[\s\-\(\)]', '', text)
    # 匹配可选加号 + 数字，总长度5-20
    return re.match(r'^\+?\d{5,20}$', cleaned) is not None

def open_direct_chat(driver, phone_number):
    url = f"https://web.whatsapp.com/send/?phone={phone_number}"
    driver.get(url)

    timeout = 30
    start = time.time()
    while time.time() - start < timeout:
        try:
            # 检查是否出现未注册提示
            error_elems = driver.find_elements(By.XPATH, "//div[contains(@aria-label, '没有注册 WhatsApp')]")
            if error_elems:
                error_text = error_elems[0].get_attribute('aria-label')
                logging.error(f"❌ 手机号 {phone_number} 未注册 WhatsApp，提示: {error_text}")
                # 推送错误到前端（需要知道当前操作的客户端名称）
                # 由于 open_direct_chat 没有 client_name 参数，需要在调用时传入
                # 我们将修改 open_direct_chat 定义，增加 client_name 参数
                
                return None
            input_box = driver.find_element(By.XPATH, "//div[@contenteditable='true' and @role='textbox' and @aria-placeholder='输入消息']")
            if input_box.is_displayed():
                logging.info(f"✅ direct link 聊天窗口加载成功，手机号: {phone_number}")
                return input_box  # 返回元素对象
        except:
            pass
        time.sleep(1)
    logging.error(f"❌ direct link 聊天窗口加载超时，手机号: {phone_number}")
    return None

def create_whatsapp_driver():
    chrome_options = Options()
    chrome_options.add_experimental_option("detach", True)
    chrome_options.add_argument("--window-size=1200,800")
    chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_options.add_experimental_option('useAutomationExtension', False)
    chrome_options.add_argument(f"--remote-debugging-port={DEBUG_PORT}")  # 使用动态端口
    chrome_options.add_argument(f"user-data-dir={WHATSAPP_PROFILE_DIR}")
    return webdriver.Chrome(options=chrome_options)

# 终止 Node.js
def stop_node_bot():
    """终止 Node.js 进程（如果正在运行）"""
    global node_process, node_started
    
    with node_lock:
        if node_process and node_process.poll() is None:
            try:
                node_process.terminate()
                node_process.wait(timeout=5)
                logging.info("🛑 Node.js 进程已终止")
            except Exception as e:
                logging.error(f"终止 Node.js 进程时出错: {e}")
                try:
                    node_process.kill()
                except:
                    pass
        node_process = None
        node_started = False

# 启动 Node.js
def start_node_bot():
    """启动 Node.js 的 WhatsApp 监听服务（如果尚未启动）"""
    global node_process, node_started
    
    with node_lock:
        if node_started:
            logging.info("Node.js 服务已在运行，跳过启动")
            return True
        
        # 获取 Node.js 脚本路径（当前文件所在目录的上级目录下的 whatsapp-bot/index.js）
        base_dir = os.path.dirname(os.path.abspath(__file__))
        node_bot_dir = os.path.join(base_dir, '..', 'whatsapp-bot')
        node_script = os.path.join(node_bot_dir, 'index.js')
        
        if not os.path.exists(node_script):
            logging.error(f"❌ Node.js 脚本不存在: {node_script}")
            return False
        
        # 检查 node 命令是否可用
        try:
            subprocess.run(['node', '--version'], capture_output=True, check=True)
        except (subprocess.CalledProcessError, FileNotFoundError):
            logging.error("❌ Node.js 未安装或不在 PATH 中")
            return False
        
        # 可选：自动安装依赖（如果 node_modules 不存在）
        node_modules = os.path.join(node_bot_dir, 'node_modules')
        if not os.path.exists(node_modules):
            logging.info("📦 未找到 node_modules，正在运行 npm install...")
            try:
                subprocess.run(['npm', 'install'], cwd=node_bot_dir, check=True, capture_output=True, text=True)
                logging.info("✅ npm install 完成")
            except subprocess.CalledProcessError as e:
                logging.error(f"❌ npm install 失败: {e.stderr}")
                return False
        
        # 启动 Node.js 进程
        try:
            # 使用 Popen 启动，不阻塞主线程
            process = subprocess.Popen(
    ['node', node_script],
    cwd=node_bot_dir,
    stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT,
    text=True,
    encoding='utf-8',          # 指定 UTF-8 编码
    errors='replace',           # 遇到无法解码的字符用 '?' 替换，避免异常
    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == 'win32' else 0
)
            node_process = process
            node_started = True
            logging.info(f"✅ Node.js 进程已启动，PID: {process.pid}")
            
            # 启动线程读取子进程输出并记录到日志
            def log_output():
                for line in process.stdout:
                    logging.info(f"[Node] {line.strip()}")
            threading.Thread(target=log_output, daemon=True).start()
            
            return True
        except Exception as e:
            logging.error(f"❌ 启动 Node.js 进程失败: {e}")
            return False

def cleanup_browsers():
    global driver
    results = []
    if driver:
        try:
            driver.quit()
            driver = None
            results.append("Selenium 浏览器已关闭")
            logging.info("Selenium 浏览器已关闭")
        except Exception as e:
            results.append(f"关闭Selenium浏览器出错: {e}")
            logging.error(f"关闭Selenium浏览器出错: {e}")
    return results

def login_to_whatsapp(driver, max_wait_minutes=10):
    """登录WhatsApp Web并定时刷新二维码"""
    global current_qr_path, rpa_status, last_qr_refresh_time
    
    logging.info("🚀 开始WhatsApp登录流程...")
    
    save_dir = "static/qr_codes"
    if not os.path.exists(save_dir):
        os.makedirs(save_dir)
    
    try:
        driver.get("https://web.whatsapp.com")
        logging.info("✅ 已打开WhatsApp Web")
    except Exception as e:
        logging.error(f"❌ 无法打开WhatsApp Web: {e}")
        return False, None
    
    # 等待二维码生成
    start_time = time.time()
    
    logging.info("⏳ 等待二维码生成...")
    while True:
        # 检查超时
        elapsed_minutes = (time.time() - start_time) / 60
        if elapsed_minutes > max_wait_minutes:  # 使用正确的变量名
            logging.error(f"⏰ 等待超时（{max_wait_minutes}分钟）")
            return False, None
        
        try:
            search_box = driver.find_element(By.XPATH, "//*[(self::input or self::div[@contenteditable='true']) and (@aria-label='搜索或开始新聊天' or @aria-label='搜索输入内容文本框')]")
            if search_box.is_displayed():
                logging.info("✅ 检测到已登录状态，登录成功！")
                global current_qr_path, rpa_status
                current_qr_path = None
                rpa_status = "已登录"
                return True, None
        except:
            pass
        try:
            # 查找二维码
            canvas = driver.find_element(By.XPATH, "//canvas[contains(@aria-label, 'Scan this QR')]")
            
            # 每5秒刷新一次二维码
            current_time = time.time()
            if current_time - last_qr_refresh_time > qr_refresh_interval:
                logging.info("✅ 二维码已找到！正在截图...")
                
                # 生成带时间戳的文件名
                timestamp = time.strftime("%Y%m%d_%H%M%S")
                file_name = f"whatsapp_qr_{timestamp}.png"
                qr_file_path = os.path.join(save_dir, file_name)
                
                # 保存二维码
                canvas.screenshot(qr_file_path)
                logging.info(f"✅ 二维码已保存到: {qr_file_path}")
                logging.info("📱 请用手机扫描此二维码登录")
                
                # 更新全局变量
                current_qr_path = qr_file_path
                rpa_status = "等待扫描二维码"
                last_qr_refresh_time = current_time
                
        except Exception as e:
            time.sleep(1)
            elapsed_seconds = int(time.time() - start_time)
            if elapsed_seconds % 10 == 0:
                logging.info(f"⏳ 等待中... 已等待 {elapsed_seconds} 秒")
    
    return False, None
    
@app.route('/api/check-qr-update')
def get_qr_code_update():
    """获取当前二维码"""
    global current_qr_path
    
    if current_qr_path and os.path.exists(current_qr_path):
        try:
            with open(current_qr_path, 'rb') as img_file:
                img_data = img_file.read()
                base64_data = base64.b64encode(img_data).decode('utf-8')
                
                return jsonify({
                    'success': True, 
                    'qr_code': f'data:image/png;base64,{base64_data}',
                    'path': current_qr_path
                })
        except Exception as e:
            return jsonify({'success': False, 'message': f'读取二维码失败: {str(e)}'})
    
    return jsonify({'success': False, 'message': '暂无二维码'})

def search_in_whatsapp(driver, search_text, timeout=30):
    """等待搜索框出现，然后输入搜索内容"""
    logging.info(f"🔍 等待搜索框出现，准备搜索: {search_text}")
    
    start_time = time.time()
    
    # 等待搜索框出现
    while time.time() - start_time < timeout:
        try:
            search_box = driver.find_element(By.XPATH,
                "//*[(self::input or self::div[@contenteditable='true']) and (@aria-label='搜索或开始新聊天' or @aria-label='搜索输入内容文本框')]")
            
            if search_box.is_displayed() and search_box.is_enabled():
                logging.info("✅ 搜索框已出现，准备输入")
                
                # 点击并输入
                search_box.click()
                time.sleep(0.5)
                
                # 清空
                from selenium.webdriver.common.keys import Keys
                search_box.send_keys(Keys.CONTROL + "a")
                search_box.send_keys(Keys.DELETE)
                time.sleep(0.5)
                
                # 输入搜索内容
                search_box.send_keys(search_text)
                time.sleep(2)
                logging.info("✅ 搜索完成")
                return True
        
        except Exception as e:
            time.sleep(1)
    
    logging.error("❌ 超时：搜索框未在指定时间内出现")
    return False

def wait_and_click_exact_match(driver, target_text, timeout=30):
    """修复版：匹配嵌套文本结构"""
    logging.info(f"🔍 精确查找'{target_text}'元素...")
    
    start_time = time.time()
    
    while time.time() - start_time < timeout:
        try:
            # 方案1：匹配外层title + 内层span文本
            xpath_query = f"//span[@title='{target_text}']/span[text()='{target_text}']"
            element = driver.find_element(By.XPATH, xpath_query)
            
            if element.is_displayed() and element.is_enabled():
                logging.info(f"✅ 找到精确匹配的'{target_text}'元素，准备点击")
                element.click()
                logging.info(f"✅ 已点击'{target_text}'")
                time.sleep(2)
                return True
        
        except Exception as e:
            # 如果方案1失败，尝试方案2
            try:
                # 方案2：直接点击外层元素（通过title匹配）
                xpath_query = f"//span[@title='{target_text}']"
                element = driver.find_element(By.XPATH, xpath_query)
                
                if element.is_displayed() and element.is_enabled():
                    logging.info(f"✅ 找到title匹配的'{target_text}'元素，准备点击")
                    element.click()
                    logging.info(f"✅ 已点击'{target_text}'")
                    time.sleep(2)
                    return True
                    
            except:
                pass
        
        time.sleep(1)
    
    logging.error(f"❌ 超时：在{timeout}秒内未找到精确匹配的'{target_text}'元素")
    return False

def wait_and_type_in_chat(driver, message, contact_name, timeout=10):
    """等待聊天输入框出现，然后点击并输入内容"""
    logging.info(f"⌨️ 等待'{contact_name}'聊天输入框并输入消息...")
    
    start_time = time.time()
    
    while time.time() - start_time < timeout:
        try:
            # 精确匹配输入框
            xpath_query = f"//div[contains(@aria-label, '{contact_name}') and @contenteditable='true']"
            input_element = driver.find_element(By.XPATH, xpath_query)
            
            if input_element.is_displayed() and input_element.is_enabled():
                logging.info("✅ 找到聊天输入框，准备输入")
                
                # 点击获取焦点
                input_element.click()
                time.sleep(0.3)
                
                # 清空内容
                input_element.clear()
                time.sleep(0.3)
                
                # 输入消息
                input_element.send_keys(message)
                logging.info(f"✅ 已输入消息: {message}")
                return True
        
        except:
            time.sleep(1)
    
    logging.error(f"❌ 超时：在{timeout}秒内未找到聊天输入框")
    return False

def click_send_button(driver, timeout=5):
    """
    点击发送按钮

    Args:
        driver: WebDriver实例
        timeout: 等待超时时间（秒）

    Returns:
        bool: 成功点击返回True，否则返回False
    """
    print("📤 查找发送按钮...")

    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 方法1：通过data-icon属性精确匹配
            xpath_query = "//span[@data-icon='wds-ic-send-filled']"
            send_button = driver.find_element(By.XPATH, xpath_query)

            if send_button.is_displayed() and send_button.is_enabled():
                print("✅ 找到发送按钮，准备点击")
                send_button.click()
                time.sleep(1)
                print("✅ 消息已发送")
                return True

        except:
            try:
                # 方法2：通过SVG的title属性匹配
                xpath_query = "//span[.//svg//title[text()='wds-ic-send-filled']]"
                send_button = driver.find_element(By.XPATH, xpath_query)

                if send_button.is_displayed() and send_button.is_enabled():
                    print("✅ 找到发送按钮（通过SVG title），准备点击")
                    send_button.click()
                    print("✅ 消息已发送")
                    return True

            except:
                time.sleep(0.5)

    print("❌ 超时：在指定时间内未找到发送按钮")
    return False

def click_plus_button(driver, timeout=10):
    """点击加号按钮（+）"""
    logging.info("➕ 查找加号按钮...")
    
    start_time = time.time()
    
    while time.time() - start_time < timeout:
        try:
            # 通过data-icon属性精确匹配
            xpath_query = "//span[@data-icon='plus-rounded']"
            plus_button = driver.find_element(By.XPATH, xpath_query)
            
            if plus_button.is_displayed() and plus_button.is_enabled():
                logging.info("✅ 找到加号按钮，准备点击")
                plus_button.click()
                logging.info("✅ 已点击加号按钮")
                time.sleep(1)  # 等待菜单展开
                return True
        
        except:
            time.sleep(0.5)
    
    logging.error("❌ 超时：未找到加号按钮")
    return False

def click_photos_and_videos(driver, timeout=10):
    """点击'照片和视频'菜单项（新版 WhatsApp Web）"""
    logging.info("📷 查找'照片和视频'按钮...")
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            # 使用 button 的 aria-label 属性定位
            btn = driver.find_element(By.XPATH, "//button[@aria-label='照片和视频']")
            if btn.is_displayed() and btn.is_enabled():
                logging.info("✅ 找到'照片和视频'按钮，准备点击")
                btn.click()
                logging.info("✅ 已点击'照片和视频'")
                time.sleep(1)
                return True
        except Exception:
            pass
        time.sleep(0.5)
    logging.error(f"⏰ 超时：在{timeout}秒内未找到'照片和视频'按钮")
    return False

def click_doc(driver, timeout=30):
    """点击'文档'菜单项（新版 WhatsApp Web）"""
    logging.info("📄 查找'文档'按钮...")
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            btn = driver.find_element(By.XPATH, "//button[@aria-label='文档']")
            if btn.is_displayed() and btn.is_enabled():
                logging.info("✅ 找到'文档'按钮，准备点击")
                btn.click()
                logging.info("✅ 已点击'文档'")
                time.sleep(1)
                return True
        except Exception:
            pass
        time.sleep(0.5)
    logging.error(f"⏰ 超时：在{timeout}秒内未找到'文档'按钮")
    return False
    
# 精确查找 Edit 控件（过滤 ComboBox）
def find_edit_control_precisely(hwnd_parent):
    """
    精确查找 Edit 控件（过滤 ComboBox）
    """
    print("🔍 精确查找 Edit 控件...")

    edit_windows = []

    def enum_controls(hwnd, _):
        class_name = win32gui.GetClassName(hwnd)
        control_id = win32gui.GetDlgCtrlID(hwnd)

        # 只查找 Edit 控件且 ID=1148
        if class_name == "Edit" and control_id == 1148:
            edit_windows.append(hwnd)

    win32gui.EnumChildWindows(hwnd_parent, enum_controls, None)
    return edit_windows

# 上传路径
def upload_photo_direct_control(png_path):
    """
    过滤 ComboBox，只操作 Edit 控件
    """
    logging.info("🔄 开始过滤 ComboBox 的文件上传流程...")

    # 查找"打开"窗口
    hwnd_open = win32gui.FindWindow("#32770", "打开")
    if hwnd_open == 0:
        logging.info("❌ 未找到文件对话框")
        return False

    # 精确查找 Edit 控件
    edit_windows = find_edit_control_precisely(hwnd_open)

    if not edit_windows:
        logging.info("❌ 未找到 Edit 控件（ID=1148）")
        return False

    hwnd_edit = edit_windows[0]
    logging.info("✅ 找到精确匹配的 Edit 控件")
    logging.info(f"发送的路径是 {png_path}")
    # 设置文件路径
    win32gui.SendMessage(hwnd_edit, win32con.WM_SETTEXT, 0, png_path)
    time.sleep(1)

    # 验证路径设置
    buffer_size = 1024
    buffer = win32gui.PyMakeBuffer(buffer_size)
    text_length = win32gui.SendMessage(hwnd_edit, win32con.WM_GETTEXT, buffer_size, buffer)
    logging.info("✅ 路径设置成功")

    # 查找"打开"按钮 - 通过控件ID=1
    hwnd_button = win32gui.GetDlgItem(hwnd_open, 1)  # AutomationId=1
    if hwnd_button == 0:
        logging.info("❌ 通过控件ID=1未找到按钮")
        return False
    # 验证按钮属性
    class_name = win32gui.GetClassName(hwnd_button)
    button_text = win32gui.GetWindowText(hwnd_button)
    if class_name != "Button":
        logging.info(f"❌ 控件类名不匹配: {class_name}")
        return False
    if button_text != "打开(&O)":
        logging.info(f"❌ 按钮文本不匹配: {button_text}")
        return False
    logging.info("✅ 找到精确匹配的'打开'按钮")

    # 点击按钮
    win32gui.SendMessage(hwnd_button, win32con.BM_CLICK, 0, 0)
    time.sleep(2)
    logging.info("✅ 文件上传完成")
    return True
    
# -------------------------------------------------------------
# 完整的业务功能
# -------------------------------------------------------------

def type_and_send(message):
    """在当前聊天窗口中输入消息并发送"""
    try:
        input_box = driver.find_element(By.XPATH, "//div[@contenteditable='true' and @role='textbox']")
        if input_box.is_displayed() and input_box.is_enabled():
            input_box.click()
            time.sleep(0.3)
            input_box.clear()
            input_box.send_keys(message)
            time.sleep(0.5)
            if click_send_button(driver):
                return True
            else:
                return False
    except Exception as e:
        logging.error(f"发送消息时出错: {e}")
        return False

def send_message_to_contact(driver, contact, message):
    """向指定好友/群组发送消息（支持复用已打开的聊天窗口）"""
    global current_chat_contact

    # 如果当前已打开该联系人的聊天窗口，直接发送
    if current_chat_contact == contact:
        logging.info("已在当前聊天窗口，直接发送...")
        if type_and_send(message):
            logging.info(f"✅ 向 {contact} 发送消息成功")
            return True
        else:
            logging.error(f"❌ 向 {contact} 发送消息失败")
            return False

    # 否则，需要打开新的聊天窗口
    logging.info(f"首次向 {contact} 发送消息，打开聊天窗口...")
    if is_phone_number(contact):
        input_box = open_direct_chat(driver, contact)
        if not input_box:
            return False
        try:
            time.sleep(2)
            input_box.click()
            time.sleep(0.3)
            input_box.clear()
            input_box.send_keys(message)
        except Exception as e:
            logging.error(f"❌ 无法操作输入框: {e}")
            return False
        if not click_send_button(driver):
            return False
    else:
        if not search_in_whatsapp(driver, contact):
            logging.error("❌ 未能点击搜索框")
            return False
        if not wait_and_click_exact_match(driver, contact):
            logging.error("❌ 未能点击目标 联系人/群组")
            return False
        if not wait_and_type_in_chat(driver, message, contact):
            logging.error("❌ 未能点击发送消息按钮")
            return False
        if not click_send_button(driver):
            logging.error("❌ 无法发送消息")
            return False

    logging.info(f"✅ 向 {contact} 发送消息成功")
    current_chat_contact = contact
    return True

def send_png(driver, users, png_path):
    print("🔄 开始操作：点击+按钮 -> 选择照片和视频") 
    if is_phone_number(users):
        if not open_direct_chat(driver, users):
            return False
        time.sleep(2)
        if not click_plus_button(driver):
            return False
        if not click_photos_and_videos(driver):
            return False
        if not upload_photo_direct_control(png_path):
            return False
        if not click_send_button(driver):
            return False
        print(f"🎉 操作完成：向{users}发送图片和视频成功")
        return True
    
    else:
        # 选中搜索框
        if not search_in_whatsapp(driver, users):
            print("❌ 未能点击搜索框")
            return False
        # 点击目标 联系人/群组
        if not wait_and_click_exact_match(driver, users):
            print("❌ 未能点击目标 联系人/群组 ")
            return False
        # 点击+按钮
        if not click_plus_button(driver):
            print("❌ 无法点击+按钮")
            return False
        # 点击照片和视频
        if not click_photos_and_videos(driver):
            print("❌ 无法点击照片和视频")
            return False
        # 打开文件
        if not upload_photo_direct_control(png_path):
            print("❌ 无法上传图片和视频")
            return False
        # 点击发送
        if not click_send_button(driver):
            print("❌ 无法发送图片和视频")
            return False

        print(f"🎉 操作完成：向{users}发送图片和视频成功")
        return True

# 向指定好友/群组发送文档
def send_doc(driver, users, doc_path):
    print("🔄 开始操作：点击+按钮 -> 选择文档") 
    if is_phone_number(users):
        if not open_direct_chat(driver, users):
            return False
        time.sleep(2)
        if not click_plus_button(driver):
            return False
        if not click_doc(driver):
            return False
        if not upload_photo_direct_control(doc_path):
            return False
        if not click_send_button(driver):
            return False
        print(f"🎉 操作完成：向{users}发送文档成功")
        return True
        
        driver.close()
        driver.switch_to.window(original_window)
        print(f"🎉 操作完成：向{users}发送文档成功")
        return True
    
    else:
        # 选中搜索框
        if not search_in_whatsapp(driver, users):
            print("❌ 未能点击搜索框")
            return False
        # 点击目标 联系人/群组
        if not wait_and_click_exact_match(driver, users):
            print("❌ 未能点击目标 联系人/群组 ")
            return False
        # 点击+按钮
        if not click_plus_button(driver):
            print("❌ 无法点击+按钮")
            return False
        # 点击文档
        if not click_doc(driver):
            print("❌ 无法点击照片和视频")
            return False
        # 打开文件
        if not upload_photo_direct_control(doc_path):
            print("❌ 无法上传文档")
            return False
        # 点击发送
        if not click_send_button(driver):
            print("❌ 无法发送图片和视频")
            return False

        print(f"🎉 操作完成：向{users}发送文档成功")
        return True

def task_processor():
    """任务处理器 - 从队列中取出任务并按顺序执行"""
    global is_processing, current_processing_task, rpa_status, current_task
    
    while True:
        try:
            # 从队列中获取任务
            task_data = task_queue.get()
            
            if task_data is None:  # 停止信号
                break
            
            task_type = task_data.get('type')
            contact = task_data.get('contact')
            file_path = task_data.get('file_path')
            message = task_data.get('message')
            callback = task_data.get('callback')
            
            logging.info(f"🎯 开始处理任务: {task_type} -> {contact}")
            
            # 更新状态
            with task_lock:
                is_processing = True
                current_processing_task = task_data
                rpa_status = f"正在处理 {task_type} 任务"
                current_task = f"{task_type}:{contact}"
            
            try:
                success = False
                
                if task_type == 'send_message':
                    success = send_message_to_contact(driver, contact, message)
                elif task_type == 'send_image':
                    success = send_png(driver, contact, file_path)
                elif task_type == 'send_document':
                    success = send_doc(driver, contact, file_path)
                
                # 执行回调函数
                if callback:
                    callback(success, f"{task_type}任务{'完成' if success else '失败'}")
                
                if success:
                    logging.info(f"✅ 任务完成: {task_type} -> {contact}")
                else:
                    logging.error(f"❌ 任务失败: {task_type} -> {contact}")
                    
            except Exception as e:
                logging.error(f"❌ 任务执行异常: {e}")
                if callback:
                    callback(False, f"任务执行异常: {str(e)}")
            
            finally:
                # 更新状态
                with task_lock:
                    is_processing = False
                    current_processing_task = None
                    rpa_status = "就绪"
                    current_task = None
                
                # 标记任务完成
                task_queue.task_done()
                
        except Exception as e:
            logging.error(f"❌ 任务处理器异常: {e}")
            time.sleep(1)

# -------------------------------------------------------------
# Flask 路由
# -------------------------------------------------------------

@app.route('/')
def index():
    """主界面"""
    return render_template('index.html')

@app.route('/api/status')
def get_status():
    """获取系统状态"""
    global driver, rpa_status, current_task, system_logs
    
    # 读取最新的日志
    try:
        with open('rpa_system.log', 'r', encoding='utf-8') as f:
            logs = f.readlines()[-20:]  # 最后20行日志
            system_logs = [log.strip() for log in logs if log.strip()]
    except:
        pass
    
    return jsonify({
        'status': rpa_status,
        'task': current_task,
        'is_running': driver is not None,
        'logs': system_logs[-10:]  # 返回最后10条日志
    })

@app.route('/api/qr-code')
def get_qr_code():
    """获取当前二维码 - 优化版"""
    global current_qr_path
    
    if current_qr_path and os.path.exists(current_qr_path):
        try:
            # 检查文件是否在最近5分钟内修改过
            file_age = time.time() - os.path.getmtime(current_qr_path)
            if file_age > 300:  # 5分钟前的二维码视为过期
                return jsonify({'success': False, 'message': '二维码已过期'})
            
            with open(current_qr_path, 'rb') as img_file:
                img_data = img_file.read()
                base64_data = base64.b64encode(img_data).decode('utf-8')
                return jsonify({
                    'success': True, 
                    'qr_code': f'data:image/png;base64,{base64_data}',
                    'path': current_qr_path
                })
        except Exception as e:
            return jsonify({'success': False, 'message': f'读取二维码失败: {str(e)}'})
    
    return jsonify({'success': False, 'message': '暂无二维码'})

@app.route('/api/start-rpa', methods=['POST'])
def start_rpa():
    """启动RPA系统"""
    global driver, rpa_status, current_qr_path
    
    try:
        if driver is None:
            def start_driver():
                global driver, rpa_status, current_qr_path
                
                try:
                    driver = create_whatsapp_driver()
                    driver.get("https://web.whatsapp.com")
                    rpa_status = "已启动，等待登录"
                    
                    login_success, qr_path = login_to_whatsapp(driver)
                    
                    if qr_path:
                        current_qr_path = qr_path
                        rpa_status = "等待扫描二维码"
                    else:
                        rpa_status = "已登录"
                        
                except Exception as e:
                    rpa_status = f"启动失败: {str(e)}"
                    logging.error(f"启动RPA失败: {e}")
            
            thread = threading.Thread(target=start_driver)
            thread.daemon = True
            thread.start()
            
            return jsonify({'success': True, 'message': 'RPA系统启动中...'})
        else:
            return jsonify({'success': False, 'message': 'RPA系统已在运行'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'启动失败: {str(e)}'})

@app.route('/api/stop-rpa', methods=['POST'])
def stop_rpa():
    """停止RPA系统"""
    global driver, rpa_status, current_qr_path, current_task
    
    try:
        if driver:
            driver.quit()
            driver = None
        
        rpa_status = "已停止"
        current_qr_path = None
        current_task = None
        
        return jsonify({'success': True, 'message': 'RPA系统已停止'})
    except Exception as e:
        return jsonify({'success': False, 'message': f'停止失败: {str(e)}'})

@app.route('/api/send-message', methods=['POST'])
def api_send_message():
    """发送消息 - 加入任务队列"""
    global driver
    
    try:
        data = request.json
        contact = data.get('contact')
        message = data.get('message')
        
        if driver is None:
            return jsonify({'success': False, 'message': '请先启动RPA系统'})
        
        if not contact or not message:
            return jsonify({'success': False, 'message': '请填写联系人和消息内容'})
        
        def callback(success, result_message):
            """任务完成后的回调函数"""
            pass  # 日志已在任务处理器中记录
        
        # 将任务加入队列
        task_data = {
            'type': 'send_message',
            'contact': contact,
            'message': message,
            'callback': callback,
            'timestamp': time.time()
        }
        
        task_queue.put(task_data)
        logging.info(f"📥 消息任务已加入队列: {contact} -> {message[:50]}...")
        
        return jsonify({
            'success': True, 
            'message': '消息任务已加入队列，等待执行',
            'queue_position': task_queue.qsize()
        })
        
    except Exception as e:
        logging.error(f"发送消息API错误: {e}")
        return jsonify({'success': False, 'message': f'发送失败: {str(e)}'})
def is_valid_path(path):
    """验证路径格式是否合理"""
    try:
        # 基本检查
        if not path or len(path.strip()) == 0:
            return False
        
        # 检查路径长度
        if len(path) > 260:  # Windows路径长度限制
            return False
        
        # 检查非法字符
        invalid_chars = ['<', '>', '"', '|', '?', '*']
        for char in invalid_chars:
            if char in path:
                return False
        
        # 检查路径结构
        if '..' in path:  # 防止路径遍历攻击
            return False
        
        # 检查文件是否有扩展名
        filename = os.path.basename(path)
        if '.' not in filename or filename.startswith('.'):
            return False
        
        return True
    except:
        return False

@app.route('/api/send-image', methods=['POST'])
def api_send_image():
    """发送图片 - 加入任务队列"""
    global driver
    
    try:
        data = request.json
        logging.info(f"🔍 接收到的完整数据: {data}")
        
        if data is None:
            logging.error("❌ 无法解析JSON数据")
            return jsonify({'success': False, 'message': '无法解析请求数据'})
        
        # 明确获取字段（前端发送的是 imagePath）
        contact = data.get('contact')
        image_path = data.get('imagePath')
        
        logging.info(f"🔍 解析结果 - 联系人: {contact}, 路径: {image_path}")
        
        if driver is None:
            return jsonify({'success': False, 'message': '请先启动RPA系统'})
        
        # 验证联系人
        if not contact:
            logging.error("❌ 联系人不能为空")
            return jsonify({'success': False, 'message': '请填写联系人'})
        
        # 验证图片路径
        if not image_path:
            logging.error("❌ 图片路径不能为空")
            return jsonify({'success': False, 'message': '请填写图片路径'})
        
        # 路径预处理
        original_path = image_path
        logging.info(f"🔍 路径处理 - 原始: '{original_path}', 处理后: '{image_path}'")
        
        # 验证路径格式
        if not is_valid_path(image_path):
            logging.error(f"❌ 路径格式错误: {image_path}")
            return jsonify({'success': False, 'message': f'路径格式错误: {image_path}'})
        
        # 验证文件是否存在
        if not os.path.exists(image_path):
            logging.error(f"❌ 文件不存在: {image_path}")
            return jsonify({'success': False, 'message': f'文件不存在: {os.path.basename(image_path)}'})
        
        # 验证文件类型
        allowed_extensions = {'.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp'}
        file_extension = os.path.splitext(image_path)[1].lower()
        if file_extension not in allowed_extensions:
            logging.error(f"❌ 不支持的文件类型: {file_extension}")
            return jsonify({
                'success': False, 
                'message': f'不支持的文件类型: {file_extension}，支持格式: {", ".join(allowed_extensions)}'
            })
        
        def callback(success, result_message):
            """任务完成后的回调函数"""
            pass  # 日志已在任务处理器中记录
        
        # 将任务加入队列
        task_data = {
            'type': 'send_image',
            'contact': contact,
            'file_path': image_path,
            'callback': callback,
            'timestamp': time.time()
        }
        
        task_queue.put(task_data)
        logging.info(f"📥 图片任务已加入队列: {contact} -> {image_path}")
        
        return jsonify({
            'success': True, 
            'message': '图片任务已加入队列，等待执行',
            'queue_position': task_queue.qsize()
        })
        
    except Exception as e:
        logging.error(f"发送图片API错误: {e}")
        return jsonify({'success': False, 'message': f'发送失败: {str(e)}'})
        
@app.route('/api/queue-status')
def get_queue_status():
    """获取任务队列状态"""
    return jsonify({
        'queue_size': task_queue.qsize(),
        'is_processing': is_processing,
        'current_task': current_processing_task
    })

@app.route('/api/send-document', methods=['POST'])
def api_send_document():
    """发送文档 - 加入任务队列"""
    global driver
    
    try:
        data = request.json
        logging.info(f"🔍 接收到的完整数据: {data}")
        
        if data is None:
            logging.error("❌ 无法解析JSON数据")
            return jsonify({'success': False, 'message': '无法解析请求数据'})
        
        # 明确获取字段（前端发送的是 docPath）
        contact = data.get('contact')
        doc_path = data.get('docPath')
        
        logging.info(f"🔍 解析结果 - 联系人: {contact}, 路径: {doc_path}")
        
        if driver is None:
            return jsonify({'success': False, 'message': '请先启动RPA系统'})
        
        # 验证联系人
        if not contact:
            logging.error("❌ 联系人不能为空")
            return jsonify({'success': False, 'message': '请填写联系人'})
        
        # 验证文档路径
        if not doc_path:
            logging.error("❌ 文档路径不能为空")
            return jsonify({'success': False, 'message': '请填写文档路径'})
        
        # 路径预处理
        original_path = doc_path
        logging.info(f"🔍 路径处理 - 原始: '{original_path}', 处理后: '{doc_path}'")
        
        # 验证路径格式
        if not is_valid_path(doc_path):
            logging.error(f"❌ 路径格式错误: {doc_path}")
            return jsonify({'success': False, 'message': f'路径格式错误: {doc_path}'})
        
        # 验证文件是否存在
        if not os.path.exists(doc_path):
            logging.error(f"❌ 文件不存在: {doc_path}")
            return jsonify({'success': False, 'message': f'文件不存在: {os.path.basename(doc_path)}'})
        
        # 验证文件类型（文档支持的类型）
        allowed_extensions = {'.pdf', '.doc', '.docx', '.txt', '.xls', '.xlsx', '.ppt', '.pptx', '.zip', '.rar'}
        file_extension = os.path.splitext(doc_path)[1].lower()
        if file_extension not in allowed_extensions:
            logging.error(f"❌ 不支持的文件类型: {file_extension}")
            return jsonify({
                'success': False, 
                'message': f'不支持的文件类型: {file_extension}，支持格式: {", ".join(allowed_extensions)}'
            })
        
        def callback(success, result_message):
            """任务完成后的回调函数"""
            pass  # 日志已在任务处理器中记录
        
        # 将任务加入队列
        task_data = {
            'type': 'send_document',
            'contact': contact,
            'file_path': doc_path,
            'callback': callback,
            'timestamp': time.time()
        }
        
        task_queue.put(task_data)
        logging.info(f"📥 文档任务已加入队列: {contact} -> {doc_path}")
        
        return jsonify({
            'success': True, 
            'message': '文档任务已加入队列，等待执行',
            'queue_position': task_queue.qsize()
        })
        
    except Exception as e:
        logging.error(f"发送文档API错误: {e}")
        return jsonify({'success': False, 'message': f'发送失败: {str(e)}'})

@app.route('/api/login-status')
def get_login_status():
    """检查 WhatsApp 登录状态"""
    global driver, rpa_status, current_qr_path
    
    try:
        if driver is None:
            return jsonify({
                'success': True, 
                'status': '未启动',
                'message': 'WhatsApp 客户端未启动'
            })
        
        # 检查是否已登录
        xpath = "//*[(self::input or self::div[@contenteditable='true']) and (@aria-label='搜索或开始新聊天' or @aria-label='搜索输入内容文本框')]"
        try:
            search_box = driver.find_element(By.XPATH, xpath)
            if search_box.is_displayed():
                return jsonify({'success': True, 'status': '已登录', 'message': 'WhatsApp 已登录'})
        except:
            pass
        
        # 检查是否有二维码
        if current_qr_path and os.path.exists(current_qr_path):
            try:
                with open(current_qr_path, 'rb') as img_file:
                    img_data = img_file.read()
                    base64_data = base64.b64encode(img_data).decode('utf-8')
                logging.info(f"二维码读取成功，大小: {len(base64_data)} 字符")
                return jsonify({
                    'success': True, 
                    'status': '等待扫描',
                    'message': '请扫描二维码登录',
                    'qr_code': f'data:image/png;base64,{base64_data}'
                })
            except Exception as e:
                logging.error(f"读取二维码失败: {e}")
                pass
        
        # 检查当前状态
        if rpa_status == "等待扫描二维码":
            return jsonify({
                'success': True, 
                'status': '等待扫描',
                'message': '等待扫描二维码'
            })
        elif rpa_status == "已登录":
            return jsonify({
                'success': True, 
                'status': '已登录',
                'message': '已登录'
            })
        
        return jsonify({
            'success': True, 
            'status': '未登录',
            'message': '未登录'
        })
        
    except Exception as e:
        return jsonify({
            'success': False, 
            'message': f'检查登录状态失败: {str(e)}'
        })

@app.route('/api/browser-status')
def get_browser_status():
    """检查浏览器运行状态 - 复用登录状态逻辑"""
    global driver
    
    try:
        if driver is None:
            return jsonify({
                'success': True,
                'status': '未启动',
                'message': '浏览器未启动',
                'is_running': False
            })
        
        # 复用登录状态检查逻辑
        try:
            # 简单的浏览器存活检查
            title = driver.title
            return jsonify({
                'success': True,
                'status': '运行中',
                'message': f'浏览器正常运行 - {title}',
                'is_running': True
            })
        except Exception as e:
            # 浏览器可能已崩溃
            driver = None
            return jsonify({
                'success': True,
                'status': '已停止',
                'message': '浏览器已停止',
                'is_running': False
            })
            
    except Exception as e:
        return jsonify({
            'success': False,
            'message': f'检查浏览器状态失败: {str(e)}'
        })

@app.route('/api/stop-browser', methods=['POST'])
def stop_browser():
    """停止浏览器：先正常关闭 Selenium 控制的浏览器，再强制结束所有 Chrome 进程"""
    results = cleanup_browsers()
    return jsonify({
        'success': True,
        'message': ' | '.join(results),
        'status': '已停止'
    })

@app.route('/api/start-login', methods=['POST'])
def start_login():
    global driver, rpa_status, is_logging_in
    
    # 获取锁，防止并发启动（但清理会中断旧线程）
    with login_lock:
        # 先清理所有浏览器
        cleanup_browsers()
        
        # 标记正在登录
        is_logging_in = True
    
    try:
        # 创建新的 driver
        driver = create_whatsapp_driver()
        
        def login_thread():
            global driver, rpa_status, current_qr_path, is_logging_in
            try:
                # 打开 WhatsApp Web
                driver.get("https://web.whatsapp.com")
                rpa_status = "已启动，等待登录"
                success, qr_path = login_to_whatsapp(driver)
                if qr_path:
                    current_qr_path = qr_path
                if success:
                    rpa_status = "已登录"
                    if ENABLE_NODE_BOT:
                        time.sleep(5)
                        threading.Thread(target=start_node_bot, daemon=True).start()
                else:
                    rpa_status = "登录失败"
            except Exception as e:
                logging.error(f"后台登录线程异常: {e}")
                rpa_status = "登录异常"
            finally:
                with login_lock:
                    is_logging_in = False
        
        thread = threading.Thread(target=login_thread)
        thread.daemon = True
        thread.start()
        
        return jsonify({'success': True, 'message': '登录流程已启动', 'status': '启动中'})
        
    except Exception as e:
        with login_lock:
            is_logging_in = False
        return jsonify({'success': False, 'message': f'启动登录失败: {str(e)}'})

@app.route('/webhook', methods=['POST'])
def webhook():
    """接收来自 Node.js 的消息，支持普通消息、媒体消息和已读事件"""
    try:
        data = request.json
        event = data.get('event', 'message')
        is_group = data.get('isGroup', False)

        if event == 'message_read':
            # 已读事件
            sender_id = data.get('from')
            sender_name = data.get('fromName', '')
            receiver_id = data.get('to')
            receiver_name = data.get('toName', '')
            group_name = data.get('groupName', '')
            my_name = data.get('myName', '我')
            body = data.get('body', '')
            timestamp = data.get('timestamp')
            from_me = data.get('fromMe')

            if is_group:
                formatted_sender = f"{group_name}——{sender_name}" if sender_name else group_name
                formatted_receiver = group_name  # 已读事件只能显示群名
            else:
                formatted_sender = sender_name or sender_id
                formatted_receiver = receiver_name or receiver_id

            log_msg = (
                f"消息已接收\n"
                f"发送人ID：{sender_id}\n"
                f"发送人：{formatted_sender}\n"
                f"接收者ID：{receiver_id}\n"
                f"接收者：{formatted_receiver}\n"
                f"时间戳：{timestamp}\n"
                f"内容：{body}"
            )
            logging.info(log_msg)
            # 保存消息到列表
            message_data = {
                'from': sender_id,
                'fromName': sender_name if not is_group else formatted_sender,
                'to': receiver_id,
                'toName': receiver_name if not is_group else formatted_receiver,
                'body': body,
                'timestamp': timestamp,
                'isGroup': is_group,
                'groupName': group_name if is_group else None,
                'fromMe': from_me
            }
            received_messages.append(message_data)
            
            # 在原有的处理之后（或之前）添加
            event_data = {
                'type': 'message_read',
                'toName': data.get('toName', ''),
                'fromName': data.get('fromName', ''),
                'body': data.get('body', ''),
                'timestamp': data.get('timestamp', time.time()),
                'isGroup': data.get('isGroup', False),
                'groupName': data.get('groupName', '')
            }
            with read_events_lock:
                read_events.append(event_data)
                # 限制列表长度，避免内存无限增长
                if len(read_events) > 200:
                    read_events.pop(0)
            logging.info(f"📖 已读事件: {event_data['toName']} 已读消息")
            
            # 限制列表长度
            if len(received_messages) > MAX_MESSAGES:
                received_messages.pop(0)

        else:
            # 普通消息
            sender_id = data.get('from')
            sender_name = data.get('fromName', '')
            receiver_id = data.get('to')
            receiver_name = data.get('toName', '')
            group_name = data.get('groupName', '')
            my_name = data.get('myName', '我')
            body = data.get('body', '')
            timestamp = data.get('timestamp')
            has_media = data.get('hasMedia', False)
            media_info = data.get('media')
            from_me = data.get('fromMe')

            if is_group:
                formatted_sender = f"{group_name}——{sender_name}" if sender_name else group_name
                formatted_receiver = f"{group_name}——{my_name}"
            else:
                formatted_sender = sender_name or sender_id
                formatted_receiver = receiver_name or receiver_id

            log_msg = (
                f"消息已接收\n"
                f"发送人ID：{sender_id}\n"
                f"发送人：{formatted_sender}\n"
                f"接收者ID：{receiver_id}\n"
                f"接收者：{formatted_receiver}\n"
                f"时间戳：{timestamp}\n"
                f"内容：{body}"
            )
            logging.info(log_msg)

            if has_media and media_info:
                mime = media_info.get('mimetype', '未知')
                filename = media_info.get('filename', '')
                base64_data = media_info.get('data', '')
                data_len = len(base64_data)
                logging.info(f"📷 媒体信息: 类型={mime}, 文件名={filename}, 数据长度={data_len} 字符")

            # 保存消息到列表
            message_data = {
                'from': sender_id,
                'fromName': sender_name if not is_group else formatted_sender,
                'to': receiver_id,
                'toName': receiver_name if not is_group else formatted_receiver,
                'body': body,
                'timestamp': timestamp,
                'isGroup': is_group,
                'groupName': group_name if is_group else None,
                'fromMe': from_me,
                'hasMedia': has_media
            }
            if has_media and media_info:
                message_data['mediaMime'] = media_info.get('mimetype', '')
                message_data['mediaFilename'] = media_info.get('filename', '')
            received_messages.append(message_data)
            if len(received_messages) > MAX_MESSAGES:
                received_messages.pop(0)

        return jsonify({'status': 'ok'}), 200
    except Exception as e:
        logging.error(f"Webhook 处理失败: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/api/received-messages', methods=['GET'])
def get_received_messages():
    since = request.args.get('since', type=int, default=0)
    global received_messages
    # 过滤出时间戳大于 since 的消息
    new_messages = [msg for msg in received_messages if msg.get('timestamp', 0) > since]
    return jsonify(new_messages)

@app.route('/api/history')
def get_history():
    """返回所有历史消息（最多100条）"""
    global received_messages
    # 按时间倒序返回（最新的在前）
    history = list(reversed(received_messages))
    return jsonify({'success': True, 'messages': history})

@app.route('/api/read-history')
def get_read_history():
    """返回所有已读事件历史（最多200条）"""
    # 注意：您的 read_events 是全局列表，存储了所有已读事件
    with read_events_lock:
        # 按时间倒序返回（最新的在前）
        history = sorted(read_events, key=lambda x: x.get('timestamp', 0), reverse=True)
        return jsonify({'success': True, 'events': history})

@app.route('/api/read-events')
def get_read_events():
    """返回自 since 时间戳之后的新已读事件"""
    since = request.args.get('since', type=float, default=0.0)
    with read_events_lock:
        # 按时间戳升序排序，筛选出 > since 的事件
        sorted_events = sorted(read_events, key=lambda x: x.get('timestamp', 0))
        new_events = [e for e in sorted_events if e.get('timestamp', 0) > since]
    return jsonify(new_events)

@app.route('/api/test-send', methods=['POST'])
def test_send():
    """测试用接口：支持单条或多条消息发送，用于风控测试"""
    data = request.json
    phone = data.get('phone')
    messages = data.get('messages')
    
    # 兼容旧格式：如果传了单个 message 字段，转为单元素列表
    if messages is None and data.get('message'):
        messages = [data.get('message')]
    
    # 参数校验
    if not phone:
        return jsonify({'success': False, 'message': '缺少手机号'})
    if not messages:
        return jsonify({'success': False, 'message': '缺少消息内容（message 或 messages 字段）'})
    if not isinstance(messages, list):
        return jsonify({'success': False, 'message': 'messages 字段必须为数组'})
    
    # 手机号格式校验（使用已有的 is_phone_number 函数）
    if not is_phone_number(phone):
        return jsonify({'success': False, 'message': '手机号格式无效'})
    
    global driver
    if driver is None:
        return jsonify({'success': False, 'message': 'RPA 系统未启动，请先登录发送客户端'})
    
    # 将每条消息加入队列
    added = 0
    for msg in messages:
        if msg and isinstance(msg, str):
            task_data = {
                'type': 'send_message',
                'contact': phone,
                'message': msg,
                'callback': lambda success, msg: None,  # 无需回调
                'timestamp': time.time()
            }
            task_queue.put(task_data)
            added += 1
    
    return jsonify({
        'success': True,
        'message': f'{added} 条消息已加入队列（当前队列长度：{task_queue.qsize()}）',
        'added': added,
        'queue_size': task_queue.qsize()
    })

@app.route('/api/<path:path>', methods=['GET', 'POST', 'PUT', 'DELETE'])
def proxy(path):
    """将 /api 下的所有请求转发到网关 (localhost:5001)"""
    gateway_url = f'http://localhost:5001/api/{path}'
    params = request.args.to_dict()
    headers = {key: value for key, value in request.headers if key.lower() != 'host'}
    try:
        if request.method == 'GET':
            resp = session.get(gateway_url, params=params, headers=headers, timeout=30)
        elif request.method == 'POST':
            resp = session.post(gateway_url, json=request.json, params=params, headers=headers, timeout=30)
        elif request.method == 'PUT':
            resp = session.put(gateway_url, json=request.json, params=params, headers=headers, timeout=30)
        elif request.method == 'DELETE':
            resp = session.delete(gateway_url, params=params, headers=headers, timeout=30)
        else:
            return jsonify({'success': False, 'message': 'Unsupported method'}), 405
        # 将网关的响应返回给前端
        response = make_response(resp.content)
        response.status_code = resp.status_code
        for key, value in resp.headers.items():
            if key.lower() not in ['content-length', 'content-encoding', 'transfer-encoding']:
                response.headers[key] = value
        return response
    except requests.exceptions.ConnectionError:
        return jsonify({'success': False, 'message': '网关服务不可用'}), 503
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

if __name__ == '__main__':
    # 确保静态目录存在
    static_dir = os.path.join(os.getcwd(), 'static', 'qr_codes')
    if not os.path.exists(static_dir):
        os.makedirs(static_dir)
    
    # 启动任务处理器线程
    task_processor_thread = threading.Thread(target=task_processor, daemon=True)
    task_processor_thread.start()
    logging.info("🚀 任务处理器已启动")
    
    app.run(debug=False, host='0.0.0.0', port=FLASK_PORT)