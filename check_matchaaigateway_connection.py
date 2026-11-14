import requests
import json
import os

def check_gateway_connection():
    # กำหนด API Key และ URL ตามที่ระบุ
    # แนะนำให้ดึงจาก Environment Variable เพื่อความปลอดภัย แต่สามารถใส่ตรงๆ เพื่อทดสอบได้ครับ
    api_key = os.environ.get("AI_API_KEY", "sk-gOz_MutKLR6w9Jj3DIFiiw")
    api_url = "https://aigateway.ntictsolution.com/v1/chat/completions"
    
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}"
    }
    
    # Payload ขั้นต่ำสำหรับการทดสอบ (ใช้โมเดลทั่วไป หรือปรับเปลี่ยนตามที่ Gateway กำหนด)
    # openthai2.0, rnd/openai/gpt-oss-120b, Qwen3.8-27B, ict-vllm/typhoon-ocr-1-5
    payload = {
        "model": "ict-vllm/typhoon-ocr-1-5", # หรือเปลี่ยนเป็นชื่อโมเดลที่ Gateway ของคุณรองรับ 
        "messages": [
            {"role": "user", "content": "ping"}
        ],
        "max_tokens": 5
    }

    print(f"กำลังเชื่อมต่อกับ AI Gateway: {api_url} ...")
    
    try:
        # ส่ง Request แบบ POST (กำหนด timeout ไว้ที่ 10 วินาทีเพื่อกันค้าง)
        response = requests.post(api_url, headers=headers, json=payload, timeout=10)
        
        # ตรวจสอบ Status Code
        if response.status_code == 200:
            data = response.json()
            print("✅ เชื่อมต่อสำเร็จ! API Gateway พร้อมใช้งาน")
            # ดึงข้อความตอบกลับตามโครงสร้าง OpenAI standard
            reply = data.get("choices", [{}])[0].get("message", {}).get("content", "")
            if reply:
                print(f"ข้อความตอบกลับ: {reply.strip()}")
            return True
        elif response.status_code == 401:
            print("❌ Unauthorized (401): API Key ไม่ถูกต้องหรือหมดอายุ")
            return False
        elif response.status_code == 404:
            print("❌ Not Found (404): ตรวจสอบ URL หรือชื่อ Model อีกครั้ง")
            return False
        else:
            print(f"⚠️ เกิดข้อผิดพลาด Status Code: {response.status_code}")
            print(f"รายละเอียด: {response.text}")
            return False

    except requests.exceptions.Timeout:
        print("❌ เกิดข้อผิดพลาด: การเชื่อมต่อหมดเวลา (Timeout)")
        return False
    except requests.exceptions.ConnectionError:
        print("❌ เกิดข้อผิดพลาด: ไม่สามารถเชื่อมต่อกับ Server ได้ (ตรวจสอบอินเทอร์เน็ตหรือ URL)")
        return False
    except Exception as e:
        print(f"❌ เกิดข้อผิดพลาดที่ไม่คาดคิด: {e}")
        return False

if __name__ == "__main__":
    check_gateway_connection()