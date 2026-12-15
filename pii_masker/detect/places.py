"""Well-known places. A 'place' found by NER that is NOT in this list is masked,
because NER often mislabels Indian person names as places."""

_MULTI = ["Sri Lanka", "New Zealand", "South Korea", "United Arab Emirates", "Abu Dhabi", "Saudi Arabia", "South Africa",
          "United States", "United Kingdom", "North America", "South America", "Middle East", "Hong Kong", "Andhra Pradesh",
          "Arunachal Pradesh", "Himachal Pradesh", "Madhya Pradesh", "Tamil Nadu", "Uttar Pradesh", "West Bengal", "New Delhi",
          "Jammu and Kashmir", "Navi Mumbai", "Greater Noida", "T. Nagar", "Anna Nagar", "Salt Lake", "Connaught Place",
          "Electronic City", "Hitech City", "North India", "South India", "East India", "West India", "Northeast India"]
KNOWN_PLACES = {p.casefold() for p in _MULTI} | {w.casefold() for w in """
India Nepal Bhutan Bangladesh Pakistan Myanmar China Japan Singapore Malaysia Indonesia Thailand Vietnam Philippines Korea
Australia UAE Dubai Qatar Oman Kuwait Bahrain Iran Iraq Israel Turkey Egypt Kenya Nigeria USA US UK Britain England Scotland
Ireland Germany France Italy Spain Portugal Netherlands Belgium Switzerland Austria Sweden Norway Denmark Finland Poland Russia
Ukraine Canada Mexico Brazil Argentina Chile Europe Asia Africa America APAC EMEA Assam Bihar Chhattisgarh Goa Gujarat Haryana
Jharkhand Karnataka Kerala Maharashtra Manipur Meghalaya Mizoram Nagaland Odisha Orissa Punjab Rajasthan Sikkim Telangana
Tripura Uttarakhand Delhi Ladakh Puducherry Pondicherry Chandigarh Lakshadweep Mumbai Bombay Kolkata Calcutta Chennai Madras
Bengaluru Bangalore Hyderabad Secunderabad Ahmedabad Pune Surat Jaipur Lucknow Kanpur Nagpur Indore Thane Bhopal Visakhapatnam
Vizag Patna Vadodara Baroda Ghaziabad Ludhiana Agra Nashik Faridabad Meerut Rajkot Varanasi Srinagar Aurangabad Dhanbad
Amritsar Allahabad Prayagraj Ranchi Howrah Coimbatore Jabalpur Gwalior Vijayawada Jodhpur Madurai Raipur Kota Guwahati Solapur
Hubli Mysore Mysuru Trichy Tiruppur Salem Erode Vellore Tirunelveli Thoothukudi Tuticorin Thanjavur Kanchipuram Hosur Nellore
Guntur Warangal Kochi Cochin Ernakulam Thiruvananthapuram Trivandrum Kozhikode Calicut Thrissur Mangalore Mangaluru Belgaum
Belagavi Gulbarga Udupi Noida Gurgaon Gurugram Dehradun Shimla Jalandhar Bhubaneswar Cuttack Siliguri Durgapur Asansol
Jamshedpur Bokaro Gaya Aligarh Moradabad Gorakhpur Jhansi Ujjain Bhilai Bikaner Ajmer Udaipur Jammu Kolhapur Sangli Nanded
Akola Amravati Latur Kurnool Tirupati Rajahmundry Kakinada Karimnagar Nizamabad Anantapur Kadapa Ongole Ooty Kodaikanal
Nagercoil Karur Dindigul Namakkal Cuddalore Villupuram Kumbakonam Pollachi Sivakasi Rameswaram Adyar Velachery Tambaram Porur
Guindy Mylapore Andheri Bandra Powai Whitefield Koramangala Indiranagar Gachibowli Dwarka Rohini Saket
""".split()}
