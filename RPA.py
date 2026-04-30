from selenium import webdriver
from selenium.webdriver.common.by import By
from Function import *
from selenium.webdriver.chrome.options import Options
import time
import os
import sys
import subprocess
import logging

driver = None

def cleanup_browsers():
    """关闭所有浏览器进程，包括Selenium驱动和系统chrome.exe"""
    global driver
    results = []
    # 关闭 Selenium 浏览器
    if driver:
        try:
            driver.quit()
            driver = None
            results.append("Selenium 浏览器已关闭")
            logging.info("Selenium 浏览器已关闭")
        except Exception as e:
            results.append(f"关闭Selenium浏览器出错: {e}")
            logging.error(f"关闭Selenium浏览器出错: {e}")
    # 强制结束所有 Chrome 进程
    try:
        result = subprocess.run(['taskkill', '/F', '/IM', 'chrome.exe'],
                                capture_output=True, text=True, timeout=10)
        if result.returncode == 0:
            msg = "所有 Chrome 进程已强制结束"
            results.append(msg)
            logging.info(msg)
        else:
            msg = f"强制结束 Chrome 进程: {result.stderr.strip()}"
            results.append(msg)
            logging.warning(msg)
    except Exception as e:
        msg = f"强制结束 Chrome 进程异常: {e}"
        results.append(msg)
        logging.error(msg)
    return results

# 保存用户自动登录信息
def create_whatsapp_driver():
    """
    创建专门用于WhatsApp的Chrome驱动
    """
    chrome_options = Options()

    # 1. 保持浏览器打开
    chrome_options.add_experimental_option("detach", True)
    # 添加调试端口
    chrome_options.add_argument("--remote-debugging-port=9222")

    # 2. 使用专门的用户数据目录（避免与主Chrome冲突）
    whatsapp_profile_dir = os.path.join(os.getcwd(), "whatsapp_chrome_profile")
    if not os.path.exists(whatsapp_profile_dir):
        os.makedirs(whatsapp_profile_dir)
        print(f"创建WhatsApp Chrome配置文件目录: {whatsapp_profile_dir}")

    chrome_options.add_argument(f"user-data-dir={whatsapp_profile_dir}")

    # 创建驱动
    driver = webdriver.Chrome(options=chrome_options)

    return driver

def main():
    cleanup_browsers()
    """WhatsApp RPA主程序"""
    # 创建浏览器驱动
    driver = create_whatsapp_driver()
    # 打开WhatsApp Web
    try:
        driver.get("https://web.whatsapp.com")
    except:
        print("登录流程失败，请检查网络或重试")
        return

    print("正在加载WhatsApp Web...")
    print("请稍等，正在等待二维码出现...")
    # 登录
    login_success, qr_path = login_to_whatsapp(driver)
    if not login_success:
        print("登录流程失败，请检查网络或重试")
    else:
        if qr_path == None:
            print(f"登录流程启动成功")
        else:
            print(f"登录流程启动成功，二维码已保存: {qr_path}")
    print("\n✅ WhatsApp RPA准备就绪！")

    # 发送✅消息/链接✅给目标 用户/群
    #send_message(driver,"星光灿烂","你们好")
    # 发送✅图片✅给目标 用户/群
    #send_png(driver, "星光灿烂",r"C:\WhatsAPP_RPA\RPA\.venv\qr_codes\123.png")
    # 发送✅文档✅给目标 用户/群
    #send_doc(driver, "星光灿烂", r"C:\soft\123.txt")
    # 获取群列表
    #GetGroupsName(driver)
    # 获取联系人列表
    #GetContacts(driver)
    # 获取群成员列表
    GetGroupMembers(driver,"星光灿烂")

if __name__ == "__main__":
    main()