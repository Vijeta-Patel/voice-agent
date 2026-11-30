"""Every line the agent speaks, per language. Short sentences, one question at a time.
Missing language -> English. Missing key -> KeyError (caught in tests)."""

PROMPTS: dict[str, dict[str, str]] = {
    "greet": {
        "hi": "Namaste. Main aapka phone sahayak hoon. Bataiye, kya kaam hai?",
        "en": "Hello. I am your phone helper. Tell me, what can I do for you?",
    },
    "ask_task_options": {
        "hi": "Kya aap bijli ka bill bharna chahte hain, ya kuch aur?",
        "en": "Do you want to pay an electricity bill, or something else?",
    },
    "clarify_two": {
        "hi": "Kya aap {a} chahte hain, ya {b}?",
        "en": "Do you want {a}, or {b}?",
    },
    "ask_consumer_no": {
        "hi": "Apna consumer number boliye. Dheere dheere boliye.",
        "en": "Please say your consumer number. Slowly, please.",
    },
    "confirm_number": {
        "hi": "Aapne kaha: {digits}. Kya yeh sahi hai? Haan ya nahi boliye.",
        "en": "You said: {digits}. Is that right? Say yes or no.",
    },
    "ask_number_chunk": {
        "hi": "Theek hai. Number ke pehle teen ank boliye.",
        "en": "Okay. Say the first three digits of the number.",
    },
    "ask_next_chunk": {
        "hi": "Ab agle teen ank boliye.",
        "en": "Now say the next three digits.",
    },
    "repeat": {
        "hi": "Maaf kijiye, mujhe samajh nahi aaya. Kripya dobara boliye.",
        "en": "Sorry, I did not catch that. Please say it again.",
    },
    "yes_no_only": {
        "hi": "Main sirf haan ya nahi poochhunga. {question}",
        "en": "I will only ask yes or no. {question}",
    },
    "announce_open": {
        "hi": "Main {app} khol raha hoon.",
        "en": "I am opening {app}.",
    },
    "announce_type": {
        "hi": "Main {what} likh raha hoon.",
        "en": "I am typing {what}.",
    },
    "announce_tap": {
        "hi": "Main {what} dabaa raha hoon.",
        "en": "I am pressing {what}.",
    },
    "read_bill": {
        "hi": "{provider} ka bill {amount} hai. Aakhri tareekh {due} hai.",
        "en": "The {provider} bill is {amount}. It is due on {due}.",
    },
    "ask_consent": {
        "hi": "Kya main {amount} ka bhugtan karun? Haan ya nahi boliye.",
        "en": "Shall I pay {amount}? Say yes or no.",
    },
    "need_family_approval": {
        "hi": "Yeh rakam badi hai. Main aapke parivaar se manzoori le raha hoon.",
        "en": "This is a large amount. I am asking your family to approve it.",
    },
    "ask_otp": {
        "hi": "Aapke phone par ek OTP aaya hoga. Kripya woh number boliye.",
        "en": "You should have received an OTP. Please say that number.",
    },
    "paid": {
        "hi": "Bhugtan ho gaya. Reference number {ref} hai. SMS bhi bhej diya hai.",
        "en": "Payment done. The reference number is {ref}. I have sent an SMS too.",
    },
    "not_paid": {
        "hi": "Theek hai, maine bhugtan nahi kiya.",
        "en": "Okay, I have not made the payment.",
    },
    "enter_pin_yourself": {
        "hi": "Ab apna UPI PIN khud daaliye. Main PIN nahi dekhta.",
        "en": "Now please enter your UPI PIN yourself. I never see your PIN.",
    },
    "stopped": {
        "hi": "Theek hai, maine sab rok diya hai.",
        "en": "Okay, I have stopped everything.",
    },
    "silence_reprompt": {
        "hi": "Kya aap wahan hain? Kripya boliye.",
        "en": "Are you there? Please say something.",
    },
    "goodbye_silence": {
        "hi": "Koi baat nahi. Main SMS bhej raha hoon. Jab chahein dobara call kijiye. Namaste.",
        "en": "No problem. I am sending you an SMS. Call again anytime. Goodbye.",
    },
    "escalate": {
        "hi": "Yahan ek anjaan screen aa gayi hai. Main ruk raha hoon aur aapke parivaar ko bata raha hoon.",
        "en": "An unexpected screen appeared. I am stopping and letting your family know.",
    },
    "cart_read": {
        "hi": "Aapki tokri mein: {items}. Kul {total}. Kya order karun?",
        "en": "Your cart has: {items}. Total {total}. Shall I place the order?",
    },
    "order_placed": {
        "hi": "Order ho gaya. Saman {eta} mein aayega.",
        "en": "Order placed. It will arrive in {eta}.",
    },
    "app_found": {
        "hi": "{app} mil gaya. Maine use screen par chamka diya hai.",
        "en": "I found {app}. It is highlighted on your screen.",
    },
    "cart_updated": {
        "hi": "Theek hai, badal diya.",
        "en": "Okay, I have changed it.",
    },
    "order_cancelled": {
        "hi": "Theek hai, order nahi kiya.",
        "en": "Okay, I did not place the order.",
    },
    "app_not_found": {
        "hi": "{app} is phone mein nahi mila.",
        "en": "I could not find {app} on this phone.",
    },
    "approval_denied": {
        "hi": "Parivaar ne manzoori nahi di. Bhugtan nahi hua.",
        "en": "Your family did not approve. Nothing was paid.",
    },
    "cant_do_yet": {
        "hi": "Yeh kaam main abhi nahi kar sakta. Aap app khulwa sakte hain ya saman mangwa sakte hain.",
        "en": "I can't do that yet. I can open an app or order groceries for you.",
    },
    "ask_items": {
        "hi": "Zaroor. Kya mangana hai? Jaise doodh, bread, ande.",
        "en": "Sure. What should I order? For example milk, bread, eggs.",
    },
    "key_not_set": {
        "hi": "Yeh suvidha abhi chalu nahi hai.",
        "en": "This feature is not set up yet.",
    },
    "payment_needs_voice": {
        "hi": "Bhugtan ke liye phone wale vyakti ka bolkar haan zaroori hai. Main yahan ruk raha hoon.",
        "en": "A payment needs a spoken yes from the phone's owner. I am stopping here.",
    },
    "llm_not_set": {
        "hi": "Yeh kaam karne ke liye LLM key set nahi hai. Main sirf app khol ya dhoondh sakta hoon.",
        "en": "LLM key not set. I can only open or find apps without it.",
    },
    "busy": {
        "hi": "Ek minute, main abhi pichhla kaam kar raha hoon. Rokna ho to 'ruko' boliye.",
        "en": "One moment, I am still working on the last task. Say stop to cancel it.",
    },
    "done": {
        "hi": "Ho gaya.",
        "en": "Done.",
    },
    "wait_fetching": {
        "hi": "Ek minute. Main aapka bill dekh raha hoon.",
        "en": "One moment. I am checking your bill.",
    },
    "bill_not_found": {
        "hi": "Is number ka bill nahi mila. Kripya number dobara boliye.",
        "en": "I could not find a bill for this number. Please say the number again.",
    },
    "ask_next_chunk_done": {
        "hi": "Aage ke teen ank boliye. Number poora ho gaya ho to 'ho gaya' boliye.",
        "en": "Say the next three digits. If the number is complete, say 'done'.",
    },
    "call_bill_only": {
        "hi": "Phone call par main abhi bijli ka bill bhar sakta hoon. Kya aap bill bharna chahte hain? Haan ya nahi boliye.",
        "en": "On a phone call I can pay your electricity bill. Do you want to pay it? Say yes or no.",
    },
    "ask_pay_bill_yes_no": {
        "hi": "Kya aap bijli ka bill bharna chahte hain?",
        "en": "Do you want to pay your electricity bill?",
    },
    "otp_invalid": {
        "hi": "OTP sahi nahi tha. Paise nahi kate. Surakshit rehne ke liye main dobara koshish nahi karunga.",
        "en": "The OTP was not accepted. No money was taken. To stay safe I will not try again.",
    },
    "device_unavailable": {
        "hi": "Abhi bill bharne ki seva uplabdh nahi hai. Kripya thodi der baad call kijiye.",
        "en": "The bill service is not available right now. Please call again later.",
    },
    "goodbye": {
        "hi": "Dhanyavaad. Namaste.",
        "en": "Thank you. Goodbye.",
    },
    "stt_not_set": {
        "hi": "Maaf kijiye, abhi main sun nahi pa raha hoon. Speech key set nahi hai.",
        "en": "Sorry, I cannot listen right now. The speech-to-text key is not set.",
    },
}


def t(key: str, lang: str = "hi", **vars: object) -> str:
    table = PROMPTS[key]
    template = table.get(lang) or table["en"]
    return template.format(**vars)
