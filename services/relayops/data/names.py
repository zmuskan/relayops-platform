"""Fixed Indian names and fictional merchants for generated fictional customers and staff.

These common Indian given names and surnames identify no real people. Fixed tuples keep
generated data identical across library versions.
"""

FIRST_NAMES: tuple[str, ...] = (
    "Aarav", "Aditi", "Aditya", "Aishwarya", "Akash", "Amrita", "Ananya", "Anil",
    "Anjali", "Ankit", "Arjun", "Arun", "Asha", "Ashok", "Bhavna", "Chetan",
    "Deepa", "Deepak", "Dev", "Divya", "Farah", "Gaurav", "Geeta", "Harish",
    "Isha", "Jaya", "Karan", "Kavita", "Kiran", "Krishna", "Lakshmi", "Madhav",
    "Mahesh", "Meera", "Mohan", "Neha", "Nikhil", "Nisha", "Pallavi", "Pankaj",
    "Pranav", "Priya", "Rahul", "Raj", "Rakesh", "Rani", "Ravi", "Rekha",
    "Rohan", "Sahil", "Sanjay", "Sanjana", "Sarita", "Shreya", "Siddharth", "Sneha",
    "Sonal", "Suresh", "Tanvi", "Uday", "Varun", "Vijay", "Vikram", "Vinod",
    "Yash", "Zoya", "Abhinav", "Akhila", "Amit", "Anand", "Anupama", "Charu",
    "Dinesh", "Faisal", "Gita", "Hema", "Imran", "Jyoti", "Manoj", "Mira",
    "Naveen", "Padma", "Parth", "Prakash", "Ritu", "Sameer", "Shalini", "Shankar",
    "Shruti", "Srinivas", "Subhash", "Swati", "Tarun", "Uma", "Vani", "Vivek",
    "Yamini", "Zubin", "Abhay", "Aparna",
)

LAST_NAMES: tuple[str, ...] = (
    "Agarwal", "Ahuja", "Bajaj", "Banerjee", "Bansal", "Bhat", "Bhatia", "Bose",
    "Chandra", "Chatterjee", "Chauhan", "Chopra", "Das", "Desai", "Deshmukh", "Dutta",
    "Ghosh", "Gokhale", "Gupta", "Iyer", "Jain", "Joshi", "Kapoor", "Kaur",
    "Khan", "Khanna", "Kulkarni", "Kumar", "Menon", "Mishra", "Mukherjee", "Naidu",
    "Nair", "Pandey", "Patel", "Pillai", "Rao", "Reddy", "Roy", "Saha",
    "Saxena", "Sethi", "Shah", "Sharma", "Shetty", "Singh", "Sinha", "Tiwari",
    "Trivedi", "Verma", "Acharya", "Adhikari", "Bedi", "Bhattacharya", "Chakraborty", "Chaudhary",
    "Dey", "Dubey", "Gandhi", "Gill", "Gowda", "Hegde", "Jadhav", "Kashyap",
    "Lal", "Mahajan", "Malhotra", "Naik", "Nambiar", "Pawar", "Prasad", "Rastogi",
    "Rathore", "Sarkar", "Sawant", "Sen", "Shinde", "Sodhi", "Srivastava", "Thakur",
    "Venkatesh", "Yadav", "Barman", "Bhonsle", "Choudhury", "Fernandes", "Kohli", "Lohia",
    "Mandal", "Mirza", "Purohit", "Rana", "Saluja", "Sengupta", "Talwar", "Vyas",
    "Wagh", "Zutshi", "Borah", "Kamat",
)

CITIES: tuple[str, ...] = (
    "Ahmedabad", "Bengaluru", "Bhopal", "Bhubaneswar", "Chandigarh", "Chennai", "Delhi",
    "Guwahati", "Hyderabad", "Jaipur", "Kochi", "Kolkata", "Lucknow", "Mumbai",
    "Nagpur", "Patna", "Pune", "Surat", "Thiruvananthapuram", "Visakhapatnam",
)

MERCHANTS: tuple[str, ...] = (
    "CityMart", "Sunrise Grocers", "Blue Banyan Books", "Copper Kettle Cafe",
    "Monsoon Market", "Cedar Lane Pharmacy", "Mango Leaf Kitchen", "Silver Kite Apparel",
    "Peacock Pantry", "Amber Bicycle Works", "Riverstone Stationery", "Lotus Field Flowers",
    "Cloudberry Home", "Marigold Organics", "Quiet Harbor Music", "Cobalt Corner Deli",
    "Pinecone Pet Supply", "Golden Hour Bakery", "Jasmine Junction", "Willow Basket",
    "Cinnamon Courtyard", "Paper Boat Crafts", "Velvet Neem Salon", "Coral Compass Travel",
    "Olive Lantern Decor", "Red Kite Toys", "Blue Door Tailors", "Saffron Spoon",
    "Maple Pebble Gifts", "Little Monsoon Cafe", "Green Mango Produce", "Copper Leaf Hardware",
    "Starling Sports House", "Mellow Marigold", "Banyan Bridge Optics", "Cloud Nine Laundry",
    "Rosewood Records", "Sunny Step Footwear", "Indigo Loom Studio", "Tamarind Table",
)

COUNTERPARTIES_UPI_SUFFIX = "@okrelay"
