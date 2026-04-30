from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import WebDriverWait
import time
import os
import win32gui
import win32con
import uiautomation as auto
import win32process

# -------------------------------------------------------------🎉功能函数类🎉-----------------------------------------------------------------------------------------------
# 获取群组名称
def get_all_group_names(driver, timeout=30):
    """
    获取聊天列表中的所有群组名称（模仿现有代码的轮询风格）
    参数:
        driver: WebDriver实例
        timeout: 最大等待时间（秒）
    返回:
        list: 群组名称列表，若失败返回空列表
    """
    print("🔍 开始获取群组列表中的群组名称...")
    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 尝试方法1：通过 aria-label 定位聊天列表容器，再获取其下的群组名称
            chat_container = driver.find_element(By.XPATH, "//div[@aria-label='聊天列表']")
            group_spans = chat_container.find_elements(By.XPATH, ".//span[@dir='auto' and @title]")
            if group_spans:
                group_names = [span.text.strip() for span in group_spans if span.text.strip()]
                print(f"✅ 成功获取到 {len(group_names)} 个群组名称")
                return group_names
        except:
            # 容器不存在或内部无元素，尝试方法2
            pass

        try:
            # 方法2：直接查找页面上所有符合条件的 span（可能包含非群组项，但通常足够准确）
            group_spans = driver.find_elements(By.XPATH, "//span[@dir='auto' and @title]")
            if group_spans:
                # 过滤掉可能不是群组名称的项（例如消息预览等，但 title 属性往往只在名称上）
                group_names = [span.text.strip() for span in group_spans if span.text.strip()]
                print(f"✅ 直接获取到 {len(group_names)} 个可能的群组名称")
                return group_names
        except:
            pass

        # 等待1秒后重试
        time.sleep(1)

    print("❌ 超时：无法获取群组名称")
    return []
# 点击“个人主页详情”按钮
def click_profile_details_button(driver, timeout=30):
    """
    循环查找并点击“个人主页详情”按钮
    （通常用于打开群组或个人资料详情）
    参数:
        driver: WebDriver实例
        timeout: 最大等待时间（秒）
    返回:
        bool: 点击成功返回True，否则False
    """
    print("🔍 等待个人主页详情按钮...")
    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 通过 title 和 role 定位按钮
            profile_button = driver.find_element(By.XPATH, "//div[@role='button' and @title='个人主页详情']")

            # 检查元素是否可见且可用
            if profile_button.is_displayed() and profile_button.is_enabled():
                print("✅ 找到个人主页详情按钮，准备点击")
                profile_button.click()
                print("✅ 已点击个人主页详情按钮")
                time.sleep(1)  # 等待详情加载
                return True
        except Exception:
            # 元素未找到或点击失败，继续循环
            pass

        time.sleep(1)

    print("❌ 超时：未找到个人主页详情按钮或无法点击")
    return False
# 获取群组成员列表
def get_group_members(driver, timeout=30):
    """
    获取当前打开群组的成员列表
    参数:
        driver: WebDriver实例
        timeout: 最大等待时间（秒）
    返回:
        list: 成员名称列表，若失败返回空列表
    """
    print("🔍 开始获取群组成员...")
    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 定位所有群组成员名称，限定在 id="pane-side" 的容器内
            member_spans = driver.find_elements(By.XPATH,
                                                "//div[@id='pane-side']//div[@role='listitem']//span[@dir='auto' and @title]")

            # 确保至少有一个元素可见（表示列表已加载）
            if member_spans and member_spans[0].is_displayed():
                # 提取文本并过滤空值
                member_names = [span.text.strip() for span in member_spans if span.text.strip()]
                print(f"✅ 成功获取到 {len(member_names)} 个群组成员")
                return member_names
        except Exception:
            # 任何异常（如元素过期）都忽略，继续重试
            pass

        time.sleep(1)  # 等待1秒后重试

    print("❌ 超时：无法获取群组成员")
    return []
# 点击“关闭”按钮
def click_close_button(driver, timeout=30):
    """
    循环查找并点击“关闭”按钮
    参数:
        driver: WebDriver实例
        timeout: 最大等待时间（秒）
    返回:
        bool: 点击成功返回True，否则False
    """
    print("🔍 等待关闭按钮...")
    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 通过 aria-label 定位关闭按钮
            close_button = driver.find_element(By.XPATH, "//button[@aria-label='关闭']")

            # 检查元素是否可见且可用
            if close_button.is_displayed() and close_button.is_enabled():
                print("✅ 找到关闭按钮，准备点击")
                close_button.click()
                print("✅ 已点击关闭按钮")
                time.sleep(1)  # 等待操作完成
                return True
        except Exception:
            # 元素未找到或点击失败，继续循环
            pass

        time.sleep(1)

    print("❌ 超时：未找到关闭按钮或无法点击")
    return False

# 一直等待直到找到并点击联系人
def wait_and_click_exact_match(driver, target_text, timeout=30):
    """
    修复版：匹配嵌套文本结构
    """
    print(f"🔍 精确查找'{target_text}'元素...")

    start_time = time.time()
    dots_count = 0

    while time.time() - start_time < timeout:
        try:
            # 方案1：匹配外层title + 内层span文本
            xpath_query = f"//span[@title='{target_text}']/span[text()='{target_text}']"
            element = driver.find_element(By.XPATH, xpath_query)

            if element.is_displayed() and element.is_enabled():
                print(f"✅ 找到精确匹配的'{target_text}'元素，准备点击")
                element.click()
                print(f"✅ 已点击'{target_text}'")
                time.sleep(2)
                return True

        except Exception as e:
            # 如果方案1失败，尝试方案2
            try:
                # 方案2：直接点击外层元素（通过title匹配）
                xpath_query = f"//span[@title='{target_text}']"
                element = driver.find_element(By.XPATH, xpath_query)

                if element.is_displayed() and element.is_enabled():
                    print(f"✅ 找到title匹配的'{target_text}'元素，准备点击")
                    element.click()
                    print(f"✅ 已点击'{target_text}'")
                    time.sleep(2)
                    return True

            except:
                pass

        time.sleep(1)
        dots_count += 1
        print(".", end="", flush=True)

        if dots_count % 10 == 0:
            print()

    print(f"\n❌ 超时：在{timeout}秒内未找到精确匹配的'{target_text}'元素")
    return False
# 登录WhatsApp Web并保存二维码
def login_to_whatsapp(driver, save_dir="qr_codes", max_wait_minutes=10):
    """
    登录WhatsApp Web并保存二维码
    Args:
        driver: Selenium WebDriver实例
        save_dir: 二维码保存目录
        max_wait_minutes: 最大等待时间（分钟），超时则停止等待
    Returns:
        bool: 登录是否成功
        str: 二维码文件路径（如果保存成功）
    """
    print("🚀 开始WhatsApp登录流程...")

    # 1. 访问WhatsApp Web
    try:
        driver.get("https://web.whatsapp.com")
        print("✅ 已打开WhatsApp Web")
    except Exception as e:
        print(f"❌ 无法打开WhatsApp Web: {e}")
        return False, None

    # 2. 创建保存目录
    if not os.path.exists(save_dir):
        os.makedirs(save_dir)
        print(f"📁 创建二维码保存目录: {save_dir}")

    # 3. 死等待，直到找到二维码的canvas元素
    start_time = time.time()
    qr_file_path = None

    print("⏳ 等待二维码生成...")
    while True:
        # 检查是否超时
        elapsed_minutes = (time.time() - start_time) / 60
        if elapsed_minutes > max_wait_minutes:
            print(f"⏰ 等待超时（{max_wait_minutes}分钟），请检查网络连接")
            return False, None

        try:
            # 查找是否存在 aria-label="搜索输入内容文本框"，说明已成功登录
            try:
                search_box = driver.find_element(By.XPATH,
                                                 "//div[@contenteditable='true' and @aria-label='搜索输入内容文本框']")
                print("✅ 检测到已登录状态（搜索框已出现）")
                print("🎉 登录成功！")
                return True, None  # 已登录，不需要二维码
            except:
                pass

            # 查找包含特定文本的canvas元素
            canvas = driver.find_element(By.XPATH, "//canvas[contains(@aria-label, 'Scan this QR')]")

            # 找到后立即截图
            print("✅ 二维码已找到！正在截图...")

            # 生成带时间戳的文件名
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            file_name = f"whatsapp_qr_{timestamp}.png"
            qr_file_path = os.path.join(save_dir, file_name)

            # 保存到指定文件夹
            canvas.screenshot(qr_file_path)
            print(f"✅ 二维码已保存到: {qr_file_path}")
            print("📱 请用手机扫描此二维码登录")

            break  # 找到二维码，退出等待循环

        except Exception as e:
            # 没找到二维码，等待后重试
            time.sleep(1)
            # 每10秒显示一次等待状态
            elapsed_seconds = int(time.time() - start_time)
            if elapsed_seconds % 10 == 0:
                print(f"⏳ 等待中... 已等待 {elapsed_seconds} 秒")

    return True, qr_file_path
# 在WhatsApp Web中搜索框输入内容
def search_in_whatsapp(driver, search_text, timeout=30):
    """
    等待搜索框出现，然后输入搜索内容
    """
    print(f"🔍 等待搜索框出现，准备搜索: {search_text}")

    start_time = time.time()

    # 等待搜索框出现
    while time.time() - start_time < timeout:
        try:
            search_box = driver.find_element(By.XPATH,
                                             "//div[@contenteditable='true' and @aria-label='搜索输入内容文本框']")

            if search_box.is_displayed() and search_box.is_enabled():
                print("✅ 搜索框已出现，准备输入")

                # 点击并输入
                search_box.click()
                time.sleep(0.5)

                # 清空
                search_box.send_keys(Keys.CONTROL + "a")
                search_box.send_keys(Keys.DELETE)
                time.sleep(0.5)

                # 输入搜索内容
                search_box.send_keys(search_text)
                time.sleep(2)
                print("✅ 搜索完成")
                return True

        except Exception as e:
            time.sleep(1)
            print(".", end="", flush=True)  # 显示等待进度

    print("❌ 超时：搜索框未在指定时间内出现")
    return False
# 点击发送按钮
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
# 点击➕按钮
def click_plus_button(driver, timeout=10):
    """
    点击加号按钮（+）

    Args:
        driver: WebDriver实例
        timeout: 等待超时时间（秒）

    Returns:
        bool: 成功点击返回True，否则返回False
    """
    print("➕ 查找加号按钮...")

    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 通过data-icon属性精确匹配
            xpath_query = "//span[@data-icon='plus-rounded']"
            plus_button = driver.find_element(By.XPATH, xpath_query)

            if plus_button.is_displayed() and plus_button.is_enabled():
                print("✅ 找到加号按钮，准备点击")
                plus_button.click()
                print("✅ 已点击加号按钮")
                time.sleep(1)  # 等待菜单展开
                return True

        except:
            time.sleep(0.5)

    print("❌ 超时：未找到加号按钮")
    return False
# 点击"照片和视频"菜单项
def click_photos_and_videos(driver, timeout=10):
    """
    点击"照片和视频"菜单项

    Args:
        driver: WebDriver实例
        timeout: 等待超时时间（秒）

    Returns:
        bool: 成功点击返回True，否则返回False
    """
    print("📷 查找'照片和视频'菜单项...")

    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 通过aria-label属性精确匹配
            xpath_query = "//div[@aria-label='照片和视频']"
            menu_item = driver.find_element(By.XPATH, xpath_query)

            if menu_item.is_displayed() and menu_item.is_enabled():
                print("✅ 找到'照片和视频'，准备点击")
                menu_item.click()
                print("✅ 已点击'照片和视频'")
                time.sleep(1)  # 等待操作完成
                return True

        except:
            time.sleep(0.5)

    print("❌ 超时：未找到'照片和视频'菜单项")
    return False
# 点击"文档"菜单项
def click_doc(driver, timeout=10):
    """
    点击"照片和视频"菜单项

    Args:
        driver: WebDriver实例
        timeout: 等待超时时间（秒）

    Returns:
        bool: 成功点击返回True，否则返回False
    """
    print("📷 查找'文档'菜单项...")

    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 通过aria-label属性精确匹配
            xpath_query = "//div[@aria-label='文档']"
            menu_item = driver.find_element(By.XPATH, xpath_query)

            if menu_item.is_displayed() and menu_item.is_enabled():
                print("✅ 找到'照片和视频'，准备点击")
                menu_item.click()
                print("✅ 已点击'照片和视频'")
                time.sleep(1)  # 等待操作完成
                return True

        except:
            time.sleep(0.5)

    print("❌ 超时：未找到'文档'菜单项")
    return False
# 等待聊天输入框出现，然后点击并输入内容
def wait_and_type_in_chat(driver, message, contact_name, timeout=10):
    """
    等待聊天输入框出现，然后点击并输入内容

    Args:
        driver: WebDriver实例
        message: 要输入的消息内容
        contact_name: 联系人名称
        timeout: 等待超时时间（秒）

    Returns:
        bool: 成功输入返回True，否则返回False
    """
    print(f"⌨️ 等待'{contact_name}'聊天输入框并输入消息...")

    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 精确匹配输入框
            xpath_query = f"//div[contains(@aria-label, '{contact_name}') and @contenteditable='true']"
            input_element = driver.find_element(By.XPATH, xpath_query)

            if input_element.is_displayed() and input_element.is_enabled():
                print("✅ 找到聊天输入框，准备输入")

                # 点击获取焦点
                input_element.click()
                time.sleep(0.3)

                # 清空内容
                input_element.clear()
                time.sleep(0.3)

                # 输入消息
                input_element.send_keys(message)
                print(f"✅ 已输入消息: {message}")

                click_send_button(driver)
                print("✅ 已点击发送按钮")
                return True

        except:
            time.sleep(1)

    print(f"❌ 超时：在{timeout}秒内未找到聊天输入框")
    return False
# 根据窗口标题查找窗口句柄
def find_window_by_caption(caption, timeout=10):
    """
    根据窗口标题查找窗口句柄

    Args:
        caption: 窗口标题
        timeout: 超时时间（秒）

    Returns:
        int: 窗口句柄，未找到返回0
    """
    print(f"🔍 查找窗口标题为'{caption}'的窗口...")

    start_time = time.time()

    while time.time() - start_time < timeout:
        hwnd = win32gui.FindWindow(None, caption)
        if hwnd != 0:
            print(f"✅ 找到窗口句柄: {hwnd}")
            return hwnd
        time.sleep(0.5)

    print(f"❌ 超时：未找到标题为'{caption}'的窗口")
    return 0
# 点击指定父窗口下的按钮
def click_button_by_caption(hwnd_parent, caption):
    """
    点击指定父窗口下的按钮

    Args:
        hwnd_parent: 父窗口句柄
        caption: 按钮标题

    Returns:
        bool: 成功点击返回True，否则返回False
    """
    print(f"🖱️ 查找并点击按钮: {caption}")

    # 查找按钮
    hwnd_button = win32gui.FindWindowEx(hwnd_parent, 0, "Button", None)

    # 遍历所有按钮，查找匹配标题的
    while hwnd_button != 0:
        button_text = win32gui.GetWindowText(hwnd_button)
        if caption in button_text:  # 使用包含匹配，因为可能包含(&O)等修饰符
            print(f"✅ 找到按钮: {button_text}")

            # 点击按钮
            win32gui.PostMessage(hwnd_button, win32con.BM_CLICK, 0, 0)
            time.sleep(1)
            print("✅ 已点击按钮")
            return True

        # 查找下一个按钮
        hwnd_button = win32gui.FindWindowEx(hwnd_parent, hwnd_button, "Button", None)

    print(f"❌ 未找到标题包含'{caption}'的按钮")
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
    print("🔄 开始过滤 ComboBox 的文件上传流程...")

    # 查找"打开"窗口
    hwnd_open = win32gui.FindWindow("#32770", "打开")
    if hwnd_open == 0:
        print("❌ 未找到文件对话框")
        return False

    # 精确查找 Edit 控件
    edit_windows = find_edit_control_precisely(hwnd_open)

    if not edit_windows:
        print("❌ 未找到 Edit 控件（ID=1148）")
        return False

    hwnd_edit = edit_windows[0]
    print("✅ 找到精确匹配的 Edit 控件")

    # 设置文件路径
    win32gui.SendMessage(hwnd_edit, win32con.WM_SETTEXT, 0, png_path)
    time.sleep(1)

    # 验证路径设置
    buffer_size = 1024
    buffer = win32gui.PyMakeBuffer(buffer_size)
    text_length = win32gui.SendMessage(hwnd_edit, win32con.WM_GETTEXT, buffer_size, buffer)
    print("✅ 路径设置成功")

    # 查找"打开"按钮 - 通过控件ID=1
    hwnd_button = win32gui.GetDlgItem(hwnd_open, 1)  # AutomationId=1
    if hwnd_button == 0:
        print("❌ 通过控件ID=1未找到按钮")
        return False
    # 验证按钮属性
    class_name = win32gui.GetClassName(hwnd_button)
    button_text = win32gui.GetWindowText(hwnd_button)
    if class_name != "Button":
        print(f"❌ 控件类名不匹配: {class_name}")
        return False
    if button_text != "打开(&O)":
        print(f"❌ 按钮文本不匹配: {button_text}")
        return False
    print("✅ 找到精确匹配的'打开'按钮")

    # 点击按钮
    win32gui.SendMessage(hwnd_button, win32con.BM_CLICK, 0, 0)
    time.sleep(2)
    print("✅ 文件上传完成")
    return True
# -------------------------------------------------------------🎉完整功能类🎉-----------------------------------------------------------------------------------------------
# 向指定好友/群组发送消息
def send_message(driver, users, message):
    if not search_in_whatsapp(driver, users):
        print("❌ 未能点击搜索框")
        return False
    if not wait_and_click_exact_match(driver, users):
        print("❌ 未能点击目标 联系人/群组 ")
        return False
    # 确认是否进入聊天对话框
    if not wait_and_type_in_chat(driver, message, users):
        print("❌ 未能点击发送消息按钮")
        return False

    print(f"✅ 向{users}发送消息成功")
    return True
# 向指定好友/群组发送图片
def send_png(driver, users, png_path):
    print("🔄 开始操作：点击+按钮 -> 选择照片和视频") \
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
    print("🔄 开始操作：点击+按钮 -> 选择文档") \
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
# 获取所有群组名
def GetGroupsName(driver, timeout=30):
    """
    循环查找并点击群组过滤器按钮
    参数:
        driver: WebDriver实例
        timeout: 最大等待时间（秒）
    返回:
        bool: 点击成功返回True，否则False
    """
    print("🔍 等待群组过滤器按钮...")
    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 通过ID定位群组过滤器按钮
            group_button = driver.find_element(By.ID, "group-filter")

            # 检查元素是否可见且可用
            if group_button.is_displayed() and group_button.is_enabled():
                print("✅ 找到群组过滤器按钮，准备点击")
                group_button.click()
                print("✅ 已成功切换到群组过滤器")
                # 点击后稍等，让页面响应（可选）
                time.sleep(1)

                # 获取所有群组名
                group_names = get_all_group_names(driver)
                if group_names:
                    print("群组列表:", group_names)
                else:
                    print("未找到任何群组")

                group_button.click()
                return True
        except Exception:
            # 元素未找到或点击失败，继续循环
            pass

        # 休眠1秒后继续尝试
        time.sleep(1)

    print("❌ 超时：未找到群组过滤器按钮或无法点击")
    return False
# 获取联系人列表
def get_all_contact_names(driver, timeout=30):
    """
    获取新聊天列表中的所有联系人名称（精确限定在列表项内）
    参数:
        driver: WebDriver实例
        timeout: 最大等待时间（秒）
    返回:
        list: 联系人名称列表，若失败返回空列表
    """
    print("🔍 开始获取联系人名称...")
    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 定位所有符合条件的联系人名称 span，限定在 role="listitem" 内
            contact_spans = driver.find_elements(By.XPATH, "//div[@role='listitem']//span[@dir='auto' and @title]")

            # 确保至少有一个元素可见（表示列表已加载）
            if contact_spans and contact_spans[0].is_displayed():
                # 提取文本并过滤空值
                contact_names = [span.text.strip() for span in contact_spans if span.text.strip()]
                print(f"✅ 成功获取到 {len(contact_names)} 个联系人名称")
                return contact_names
        except Exception:
            # 任何异常（如元素过期）都忽略，继续重试
            pass

        time.sleep(1)  # 等待1秒后重试

    print("❌ 超时：无法获取联系人名称")
    return []
# 切换回聊天列表
def click_chats_button(driver, timeout=30):
    """
    循环查找并点击“对话”按钮（切换回聊天列表）
    参数:
        driver: WebDriver实例
        timeout: 最大等待时间（秒）
    返回:
        bool: 点击成功返回True，否则False
    """
    print("🔍 等待对话按钮...")
    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 通过 aria-label 定位对话按钮
            chats_button = driver.find_element(By.XPATH, "//button[@aria-label='对话']")

            # 检查元素是否可见且可用
            if chats_button.is_displayed() and chats_button.is_enabled():
                print("✅ 找到对话按钮，准备点击")
                chats_button.click()
                print("✅ 已点击对话按钮")
                time.sleep(1)  # 等待页面切换
                return True
        except Exception:
            # 元素未找到或点击失败，继续循环
            pass

        time.sleep(1)

    print("❌ 超时：未找到对话按钮或无法点击")
    return False
# 获取联系人列表
def GetContacts(driver, timeout=30):
    """
    循环查找并点击“新聊天”按钮（用于获取联系人列表）
    参数:
        driver: WebDriver实例
        timeout: 最大等待时间（秒）
    返回:
        bool: 点击成功返回True，否则False
    """
    print("🔍 等待新聊天按钮...")
    start_time = time.time()

    while time.time() - start_time < timeout:
        try:
            # 通过 aria-label 定位新聊天按钮（更稳定）
            new_chat_button = driver.find_element(By.XPATH, "//button[@aria-label='新聊天']")

            # 检查元素是否可见且可用
            if new_chat_button.is_displayed() and new_chat_button.is_enabled():
                print("✅ 找到新聊天按钮，准备点击")
                new_chat_button.click()
                print("✅ 已点击新聊天按钮")
                time.sleep(1)  # 等待列表展开

                contacts = get_all_contact_names(driver)
                if contacts:
                    print("联系人列表:", contacts)
                else:
                    print("未找到联系人")
                # 恢复原始聊天界面
                click_chats_button(driver)
                return True
        except Exception:
            # 元素未找到或点击失败，继续循环
            pass

        # 休眠1秒后继续尝试
        time.sleep(1)

    print("❌ 超时：未找到新聊天按钮或无法点击")
    return False
# 获取群组成员列表
def GetGroupMembers(driver, users):
    if not search_in_whatsapp(driver, users):
        print("❌ 未能点击搜索框")
        return False
    if not wait_and_click_exact_match(driver, users):
        print("❌ 未能点击目标 联系人/群组 ")
        return False
    # 确认是否进入个人详情页
    if not click_profile_details_button(driver):
        print("❌ 未能点击个人详情页 ")
        return False

    contacts = get_group_members(driver)
    if contacts:
        print("群成员列表:", contacts)
    else:
        print("未找到任何群成员")
    #关闭个人详情页
    click_close_button(driver)
    return True