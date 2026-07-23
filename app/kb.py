from sentence_transformers import SentenceTransformer
import numpy as np

KB_ENTRIES = [
    {
        "question": "What are your opening hours?",
        "answer": "We are open Monday to Friday 5 AM to 11 PM, Saturday 7 AM to 9 PM, and Sunday 8 AM to 6 PM.",
    },
    {
        "question": "What membership plans do you offer and what is the pricing?",
        "answer": "We offer three plans: Basic at 999 rupees per month with gym floor access, Premium at 1999 rupees per month with gym floor plus all classes sauna and diet consultation, and Student at 599 rupees per month with valid student ID for gym floor access.",
    },
    {
        "question": "Do you offer corporate memberships?",
        "answer": "Yes, we offer corporate plans for companies with 10 or more employees at a 20 percent discount on Premium memberships. Contact us for a custom quote for your organization.",
    },
    {
        "question": "What is your guest pass policy?",
        "answer": "Premium members get 5 guest passes per year, Basic members get 2, and Student members get 2. Each guest pass allows one visit for one guest. Guests must sign a waiver at the front desk.",
    },
    {
        "question": "Do you offer a free trial?",
        "answer": "Yes! We offer a 7-day free trial with full gym access. No payment required. Just bring a photo ID to the front desk to get started.",
    },
    {
        "question": "Do you have personal training?",
        "answer": "Yes, personal training sessions are available at 800 rupees per session or 2500 rupees for a 4 session pack. All trainers are certified. Book through the front desk or during your call.",
    },
    {
        "question": "Do you offer yoga classes?",
        "answer": "Yes, we have Yoga Flow classes on Monday and Wednesday at 7 AM and a Power Yoga session on Saturday at 8 AM. Premium members can join for free. Others pay 200 rupees per class.",
    },
    {
        "question": "Do you have Zumba classes?",
        "answer": "Yes! Zumba classes are held every Tuesday and Thursday at 6 PM and Saturday at 9 AM. Premium members join free. Walk-ins pay 250 rupees per session.",
    },
    {
        "question": "Do you offer HIIT classes?",
        "answer": "Yes, HIIT Blast classes run Tuesday and Thursday at 6 PM and Saturday at 11 AM. These are high-intensity 45-minute sessions. Free for Premium members.",
    },
    {
        "question": "Do you have CrossFit?",
        "answer": "Yes, CrossFit sessions are available Monday Wednesday and Friday at 5 PM. Led by certified CrossFit coaches. Free for Premium, 300 rupees per session for others.",
    },
    {
        "question": "What strength training facilities do you have?",
        "answer": "We have a fully equipped strength training zone with free weights, squat racks, bench press stations, cable machines, and deadlift platforms. Available to all members during gym hours.",
    },
    {
        "question": "Do you offer diet or nutrition consultation?",
        "answer": "Yes, our in-house nutritionist offers diet consultation. Premium members get one free session per month. Others can book at 500 rupees per session. Personalized meal plans are included.",
    },
    {
        "question": "What is your locker policy?",
        "answer": "Day-use lockers are free for all members. Bring your own lock or purchase one at the front desk for 150 rupees. Permanent locker rentals are 300 rupees per month.",
    },
    {
        "question": "Is there parking available?",
        "answer": "Yes, we have a free parking lot with 50 car spaces and 30 two-wheeler spaces. Parking is available for all members and guests during gym hours.",
    },
    {
        "question": "What are your holiday timings?",
        "answer": "On public holidays we operate with reduced hours: 8 AM to 2 PM. We are closed on Republic Day, Independence Day, and Diwali. Check our app or call for specific holiday schedules.",
    },
    {
        "question": "Can I freeze my membership?",
        "answer": "Yes, you can freeze your membership for up to 3 months per year at no cost. Freezes take effect from the next billing cycle. Visit the front desk or call us to freeze.",
    },
    {
        "question": "What is the cancellation policy?",
        "answer": "You can cancel anytime with 30 days notice. No cancellation fee. Your access continues until the end of the current billing period. Refunds are not provided for partial months.",
    },
    {
        "question": "Do you allow children?",
        "answer": "Children under 16 are not allowed on the gym floor. We have a supervised kids play area for children aged 4 to 12 available during peak hours from 8 AM to 12 PM on weekends.",
    },
    {
        "question": "What payment methods do you accept?",
        "answer": "We accept UPI, credit and debit cards, net banking, and cash. You can also set up auto-pay through UPI or card for monthly billing. EMI options are available for annual plans.",
    },
    {
        "question": "Where is PulseFit located and how do I contact you?",
        "answer": "We are located at 42 Sardar Patel Road, Navrangpura, Ahmedabad. Call us at 079-4123-4567 or email info@pulsefitgym.in. We are a 2-minute walk from Navrangpura BRTS stop.",
    },
    {
        "question": "What classes do you offer and when?",
        "answer": "We run Yoga Flow Monday and Wednesday 7 AM, HIIT Blast Tuesday and Thursday 6 PM, Spin Class Wednesday and Friday 5:30 PM, Zumba Tuesday Thursday and Saturday, CrossFit Monday Wednesday Friday 5 PM, and Boxing Basics Saturday 10 AM.",
    },
    {
        "question": "How do I book a class?",
        "answer": "You can book classes through our app, at the front desk, or by calling us. Classes can be booked up to 7 days in advance. Cancellations must be made at least 2 hours before the class.",
    },
]

# Load model and pre-compute KB embeddings once at import time
_model = SentenceTransformer("all-MiniLM-L6-v2")
# Embed question + answer together so answer keywords improve matching
_kb_texts = [f"{e['question']} {e['answer']}" for e in KB_ENTRIES]
_kb_embeddings = _model.encode(_kb_texts, normalize_embeddings=True)


def search_kb(query: str, threshold: float = 0.35) -> dict | None:
    """Return best matching KB entry + score, or None if below threshold.

    Uses cosine similarity via dot product on L2-normalized vectors.
    Threshold lowered from 0.6 to 0.35 to match more natural voice queries.
    """
    query_embedding = np.array(_model.encode([query], normalize_embeddings=True))
    scores = np.dot(_kb_embeddings, query_embedding.T).flatten()
    best_idx = int(np.argmax(scores))
    best_score = float(scores[best_idx])

    if best_score < threshold:
        return None

    return {
        "question": KB_ENTRIES[best_idx]["question"],
        "answer": KB_ENTRIES[best_idx]["answer"],
        "score": round(best_score, 4),
    }


# Standalone test: python -m app.kb
if __name__ == "__main__":
    test_queries = [
        "What time do you open?",
        "How much does a membership cost?",
        "Can I bring a friend?",
        "Do you have yoga?",
        "Where is the gym?",
        "Do you have parking?",
        "Can I freeze my plan?",
        "Do you allow kids?",
        "What's the weather like today?",  # should return None
    ]
    for q in test_queries:
        result = search_kb(q)
        print(f"Q: {q}")
        if result:
            print(f"  Match (score={result['score']}): {result['question']}")
            print(f"  Answer: {result['answer']}")
        else:
            print("  No match above threshold.")
        print()
