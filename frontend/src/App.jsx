import { useEffect, useRef, useState } from "react";
import { BrowserRouter, Link, Navigate, Outlet, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";
import { GoogleOAuthProvider, useGoogleOAuth } from "@react-oauth/google";
import { useForm } from "react-hook-form";
import { FiArrowUpRight, FiBell, FiCalendar, FiCheckCircle, FiChevronLeft, FiChevronRight, FiClock, FiCreditCard, FiEdit2, FiEye, FiEyeOff, FiHome, FiLogOut, FiMail, FiMenu, FiPhone, FiScissors, FiSearch, FiSettings, FiTrash2, FiUsers, FiX } from "react-icons/fi";
import { FcGoogle } from "react-icons/fc";
import Swal from "sweetalert2";
import authSalon from "./assets/auth-salon.png";
import heroBraids from "./assets/hero-braids.png";
import heroStyling from "./assets/hero-styling.png";
import heroCurls from "./assets/hero-curls.png";
import api from "./api";
import { AuthProvider, useAuth } from "./AuthContext";
import "./App.css";

const toast = Swal.mixin({
  toast: true,
  position: "top-end",
  showConfirmButton: false,
  timer: 2800,
  timerProgressBar: true,
});

const APPOINTMENT_PAGE_SIZE = 3;

let initializedGoogleClientId = "";
let activeGoogleCredentialHandler = null;

const HERO_SLIDES = [
  {
    image: heroBraids,
    eyebrow: "Your beauty, our artistry",
    heading: "Braids that make you feel unmistakably you.",
    description: "Discover protective styles, thoughtful care, and a look created just for you by our salon team.",
    hairstylesLabel: "Explore hairstyles",
    bookingLabel: "Book an appointment",
  },
  {
    image: heroStyling,
    eyebrow: "Care in every detail",
    heading: "A little time for you. A style made to last.",
    description: "Settle into a welcoming salon experience and let our stylists bring your next look to life.",
    hairstylesLabel: "Browse our styles",
    bookingLabel: "Book your visit",
  },
  {
    image: heroCurls,
    eyebrow: "Find your signature look",
    heading: "Feel confident in every curl.",
    description: "From natural texture to polished finishes, find the service that fits your style and your day.",
    hairstylesLabel: "Find your style",
    bookingLabel: "Reserve your visit",
  },
];

const AUTH_BACKGROUND_IMAGES = [authSalon, ...HERO_SLIDES.map((slide) => slide.image)];
const REVEAL_VARIANTS = ["fade-up", "fade-left", "fade-right", "zoom-in"];

function getErrorMessage(error, fallback) {
  const data = error.response?.data;
  if (typeof data === "string") return fallback;
  if (!data || typeof data !== "object") return fallback;
  if (typeof data.detail === "string") return data.detail;
  const messages = Object.values(data)
    .flat(Infinity)
    .filter((message) => typeof message === "string");
  return messages.join(" ") || fallback;
}

function showError(error, fallback) {
  return Swal.fire({
    icon: "error",
    title: "Something went wrong",
    text: getErrorMessage(error, fallback),
    confirmButtonColor: "#75445f",
  });
}

function statusClass(status) {
  return `status-badge status-${status}`;
}

function statusLabel(status) {
  return status.charAt(0).toUpperCase() + status.slice(1);
}

function depositStatusLabel(status) {
  const labels = {
    unpaid: "Unpaid",
    pending: "Awaiting payment",
    paid: "Paid",
    failed: "Failed",
    expired: "Expired",
    review: "Needs review",
  };
  return labels[status] || status;
}

const shownDepositFailureAlerts = new Set();
const RECENT_DEPOSIT_FAILURE_WINDOW_MS = 5 * 60 * 1000;

function showDepositFailureAlert(appointment) {
  const alertKey = `${appointment.id}:${appointment.deposit_updated_at}`;
  if (shownDepositFailureAlerts.has(alertKey)) return;
  shownDepositFailureAlerts.add(alertKey);

  const detail = appointment.deposit_status_detail
    || "M-Pesa could not complete your deposit. Please check the details and try again.";
  const title = detail.includes("PIN entered was incorrect")
    ? "Incorrect M-Pesa PIN"
    : detail.includes("balance is insufficient")
      ? "Insufficient M-Pesa balance"
      : "M-Pesa payment failed";

  return Swal.fire({
    icon: "error",
    title,
    text: `Booking #${appointment.id}: ${detail}`,
    confirmButtonColor: "#75445f",
    customClass: { popup: "swal2-payment-alert" },
  });
}

function isRecentDepositFailure(appointment) {
  const updatedAt = new Date(appointment.deposit_updated_at).getTime();
  const age = Date.now() - updatedAt;
  return Number.isFinite(updatedAt) && age >= 0 && age <= RECENT_DEPOSIT_FAILURE_WINDOW_MS;
}

function proofStatusLabel(status) {
  const labels = {
    pending: "Awaiting admin review",
    verified: "Verified by admin",
    rejected: "Rejected — please resubmit",
  };
  return labels[status] || status;
}

function refundStatusLabel(status) {
  const labels = {
    pending: "Awaiting salon review",
    approved: "Approved — awaiting manual transfer",
    declined: "Not approved",
    refunded: "Refund recorded",
  };
  return labels[status] || status;
}

function formatPaymentDateTime(value) {
  if (!value) return "Unavailable";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Unavailable";
  return date.toLocaleString("en-KE", {
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    second: "2-digit",
    timeZoneName: "short",
  });
}

function formatAppointmentDate(value) {
  const [year, month, day] = value.split("-");
  const monthLabel = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][Number(month) - 1];
  return monthLabel ? `${Number(day)} ${monthLabel} ${year}` : value;
}

function cancellationReasonLabel(reason) {
  const labels = {
    schedule_change: "My schedule changed",
    personal: "Personal or family matter",
    wrong_time: "I selected the wrong date or time",
    service_change: "I want a different service",
    no_longer_needed: "I no longer need the appointment",
    other: "Other",
  };
  return labels[reason] || reason;
}

function scrollToSectionId(sectionId) {
  const section = document.getElementById(sectionId);
  if (!section) return;

  const headerHeight = document.querySelector(".header")?.getBoundingClientRect().height || 0;
  const top = section.getBoundingClientRect().top + window.scrollY - headerHeight;
  const root = document.documentElement;
  root.style.scrollBehavior = "auto";
  window.scrollTo(0, top);
  requestAnimationFrame(() => {
    root.style.scrollBehavior = "";
  });
}

async function fetchAllResults(endpoint) {
  const results = [];
  let page = 1;
  let hasNextPage = true;

  while (hasNextPage) {
    const { data } = await api.get(endpoint, { params: { page } });
    if (Array.isArray(data)) return data;
    results.push(...(data.results || []));
    hasNextPage = Boolean(data.next);
    page += 1;
  }

  return results;
}

function Header() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    if (!location.hash) return undefined;
    const frame = requestAnimationFrame(() => {
      scrollToSectionId(location.hash.slice(1));
    });
    return () => cancelAnimationFrame(frame);
  }, [location.pathname, location.hash]);

  const scrollToSection = (event, section) => {
    setOpen(false);
    event.preventDefault();
    if (location.pathname !== "/" || location.hash !== `#${section}`) {
      navigate(`/#${section}`);
      return;
    }
    scrollToSectionId(section);
  };

  if (user?.role === "admin") {
    return (
      <header className="header admin-header">
        <Link className="brand" to="/admin">
          <span className="brand-mark">L</span>
          <span>Luxe Hair Studio</span>
        </Link>
        <div className="admin-header-actions">
          <span>Administrator</span>
          <button className="link-button" onClick={logout}>Log out</button>
        </div>
      </header>
    );
  }
  return (
    <header className="header">
      <Link className="brand" to="/" onClick={() => setOpen(false)}>
        <span className="brand-mark">L</span>
        <span>Luxe Hair Studio</span>
      </Link>
      <button className="menu-button" onClick={() => setOpen((isOpen) => !isOpen)} aria-label="Toggle menu" aria-expanded={open} aria-controls="site-navigation">
        {open ? <FiX /> : <FiMenu />}
      </button>
      <nav id="site-navigation" className={open ? "nav open" : "nav"} aria-label="Main navigation">
        <Link className={location.pathname === "/" && !location.hash ? "active" : ""} aria-current={location.pathname === "/" && !location.hash ? "page" : undefined} to="/" onClick={() => setOpen(false)}>Home</Link>
        <Link className={location.pathname.startsWith("/hairstyles") ? "active" : ""} aria-current={location.pathname.startsWith("/hairstyles") ? "page" : undefined} to="/hairstyles" onClick={() => setOpen(false)}>Hairstyles</Link>
        <a className={location.hash === "#about" ? "active" : ""} aria-current={location.hash === "#about" ? "location" : undefined} href="/#about" onClick={(event) => scrollToSection(event, "about")}>About</a>
        <a className={location.hash === "#contact" ? "active" : ""} aria-current={location.hash === "#contact" ? "location" : undefined} href="/#contact" onClick={(event) => scrollToSection(event, "contact")}>Contact</a>
        {user ? (
          <>
            {user.role === "admin" && <Link to="/admin" onClick={() => setOpen(false)}>Admin</Link>}
            <Link className={`nav-bookings-link${location.pathname === "/dashboard" ? " active" : ""}`} aria-current={location.pathname === "/dashboard" ? "page" : undefined} to="/dashboard" onClick={() => setOpen(false)}>My bookings</Link>
            <button className="link-button nav-logout" onClick={logout}><FiLogOut />Log out</button>
          </>
        ) : (
          <>
            <Link to="/login" onClick={() => setOpen(false)}>Login</Link>
            <Link className="nav-cta" to="/register" onClick={() => setOpen(false)}>Register</Link>
          </>
        )}
      </nav>
    </header>
  );
}

function Footer() {
  return (
    <footer className="footer">
      <div><span className="brand-mark">L</span><h3>Luxe Hair Studio</h3><p>Beautiful hair, confident you.</p></div>
      <div><h4>Contact us</h4><p>Nairobi, Kenya</p><a href="tel:0710307558"><FiPhone /> 0710 307 558</a><a href="mailto:luxehair@gmail.com">luxehair@gmail.com</a></div>
      <div><h4>Opening hours</h4><p>Monday - Saturday</p><p>9:00 AM - 6:00 PM</p><Link to="/#contact">Get in touch with us</Link></div>
    </footer>
  );
}

function Layout({ children }) {
  const mainRef = useRef(null);

  useEffect(() => {
    const main = mainRef.current;
    if (!main || !("IntersectionObserver" in window) || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      return undefined;
    }

    const observedElements = new WeakSet();
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) {
          entry.target.classList.add("is-visible");
          observer.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -32px 0px" });

    const observeRevealElements = (node) => {
      if (node.nodeType !== 1) return;
      const elements = [];
      if (node.matches("[data-reveal]")) elements.push(node);
      elements.push(...node.querySelectorAll("[data-reveal]"));
      elements.forEach((element) => {
        if (observedElements.has(element)) return;
        observedElements.add(element);
        observer.observe(element);
      });
    };

    main.classList.add("scroll-reveals-enabled");
    observeRevealElements(main);
    const mutationObserver = new MutationObserver((records) => {
      records.forEach((record) => record.addedNodes.forEach(observeRevealElements));
    });
    mutationObserver.observe(main, { childList: true, subtree: true });

    return () => {
      observer.disconnect();
      mutationObserver.disconnect();
      main.classList.remove("scroll-reveals-enabled");
    };
  }, []);

  return <><Header /><main ref={mainRef}>{children}</main><Footer /></>;
}

function Home() {
  const heroRef = useRef(null);
  const [hairstyles, setHairstyles] = useState([]);
  const [loadError, setLoadError] = useState("");
  const [activeSlide, setActiveSlide] = useState(0);
  const [isCarouselPaused, setIsCarouselPaused] = useState(false);

  useEffect(() => {
    api.get("/hairstyles/?ordering=-created_at")
      .then(({ data }) => setHairstyles(data.results || data))
      .catch(() => setLoadError("We couldn't load the hairstyle menu. Please try again shortly."));
  }, []);

  useEffect(() => {
    if (isCarouselPaused) return undefined;
    const intervalId = window.setInterval(() => {
      setActiveSlide((current) => (current + 1) % HERO_SLIDES.length);
    }, 5000);
    return () => window.clearInterval(intervalId);
  }, [activeSlide, isCarouselPaused]);

  useEffect(() => {
    const hero = heroRef.current;
    if (!hero) return undefined;

    let frameId = 0;
    const prefersReducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
    const updateParallax = () => {
      if (frameId) return;
      frameId = window.requestAnimationFrame(() => {
        const { top } = hero.getBoundingClientRect();
        const offset = prefersReducedMotion.matches ? 0 : Math.max(-36, Math.min(36, top * 0.12));
        hero.style.setProperty("--hero-parallax-offset", `${offset}px`);
        frameId = 0;
      });
    };

    updateParallax();
    window.addEventListener("scroll", updateParallax, { passive: true });
    window.addEventListener("resize", updateParallax);
    prefersReducedMotion.addEventListener("change", updateParallax);

    return () => {
      window.removeEventListener("scroll", updateParallax);
      window.removeEventListener("resize", updateParallax);
      prefersReducedMotion.removeEventListener("change", updateParallax);
      if (frameId) window.cancelAnimationFrame(frameId);
    };
  }, []);

  const showPreviousSlide = () => {
    setActiveSlide((current) => (current - 1 + HERO_SLIDES.length) % HERO_SLIDES.length);
  };
  const showNextSlide = () => {
    setActiveSlide((current) => (current + 1) % HERO_SLIDES.length);
  };
  const slide = HERO_SLIDES[activeSlide];

  return (
    <Layout>
      <section
        ref={heroRef}
        className="hero-section hero-carousel"
        aria-label="Featured salon services"
        aria-roledescription="carousel"
        onMouseEnter={() => setIsCarouselPaused(true)}
        onMouseLeave={() => setIsCarouselPaused(false)}
      >
        {HERO_SLIDES.map((item, index) => {
          const relativeIndex = (index - activeSlide + HERO_SLIDES.length) % HERO_SLIDES.length;
          const offset = relativeIndex > HERO_SLIDES.length / 2 ? relativeIndex - HERO_SLIDES.length : relativeIndex;
          return (
            <div
              key={item.image}
              className={`hero-slide-image${index === activeSlide ? " active" : ""}`}
              style={{ transform: `translate3d(${offset * 100}%, 0, 0)` }}
              aria-hidden="true"
            >
              <div className="hero-slide-parallax">
                <div className="hero-slide-photo" style={{ backgroundImage: `url("${item.image}")` }} />
              </div>
            </div>
          );
        })}
        <div className="hero-carousel-overlay" aria-hidden="true" />
        <div className="hero-carousel-content">
          <div className="hero-carousel-copy" aria-live={isCarouselPaused ? "polite" : "off"}>
            <p className="eyebrow hero-carousel-eyebrow">{slide.eyebrow}</p>
            <h1>{slide.heading}</h1>
            <p>{slide.description}</p>
          <div className="hero-actions">
              <Link className="primary-button" to="/hairstyles">{slide.hairstylesLabel} <FiArrowUpRight /></Link>
              <Link className="hero-secondary-button" to="/book-appointment">{slide.bookingLabel} <FiArrowUpRight /></Link>
            </div>
          </div>
        </div>
        <button className="hero-carousel-arrow hero-carousel-previous" type="button" aria-label="Previous slide" onClick={showPreviousSlide}>
          <FiChevronLeft aria-hidden="true" />
        </button>
        <button className="hero-carousel-arrow hero-carousel-next" type="button" aria-label="Next slide" onClick={showNextSlide}>
          <FiChevronRight aria-hidden="true" />
        </button>
        <div className="hero-carousel-pagination" role="group" aria-label="Choose a slide">
          {HERO_SLIDES.map((item, index) => (
            <button
              key={item.eyebrow}
              type="button"
              className={`hero-carousel-dot${index === activeSlide ? " active" : ""}`}
              aria-label={`Show slide ${index + 1}: ${item.eyebrow}`}
              aria-current={index === activeSlide ? "true" : undefined}
              onClick={() => setActiveSlide(index)}
            />
          ))}
        </div>
      </section>
      <section className="section">
        <p className="eyebrow centered" data-reveal="fade-up">Our specialties</p>
        <h2 data-reveal="zoom-in" style={{ "--reveal-delay": "90ms" }}>Explore our hairstyles</h2>
        <div className="service-grid">
          {hairstyles.map((item, index) => <HairstyleCard key={item.id} item={item} index={index} />)}
        </div>
        {loadError && <p className="catalog-message error-message">{loadError}</p>}
        {!loadError && hairstyles.length === 0 && <p className="catalog-message">New styles are coming soon. Please check back shortly.</p>}
      </section>
      <section id="about" className="about-section about-story">
        <div className="about-story-image" role="img" aria-label="Stylist caring for a client's hair" data-reveal="fade-left">
          <div className="about-image-note"><span>Our promise</span><strong>Leave feeling like your best self.</strong></div>
        </div>
        <div className="about-story-content" data-reveal="fade-right" style={{ "--reveal-delay": "120ms" }}>
          <p className="eyebrow">About Luxe Hair Studio</p>
          <h2>Welcome to our salon - where beauty meets confidence.</h2>
          <p>At our salon, we believe beauty is more than appearance; it is confidence, self-expression, and feeling good about yourself. Our mission is to help every client look beautiful, feel confident, and leave with a smile.</p>
          <p>We are passionate about hair styling and committed to creating a welcoming, comfortable, and friendly experience. From elegant braids and stylish weaves to natural hair care and trendy haircuts, our stylists are here to bring your vision to life.</p>
          <div className="about-promises">
            <div><span>01</span><strong>Thoughtful care</strong></div>
            <div><span>02</span><strong>Your style, your way</strong></div>
            <div><span>03</span><strong>A warm welcome</strong></div>
          </div>
          <Link className="primary-button" to="/hairstyles">Explore our services <FiArrowUpRight /></Link>
        </div>
      </section>
      <section id="contact" className="contact-section">
        <div className="contact-intro" data-reveal="fade-left">
          <p className="eyebrow">Get in touch</p>
          <h2>We'd love to welcome you.</h2>
          <p>Questions about a service or ready for a fresh look? Reach out to our team or book your visit online.</p>
          <Link className="primary-button" to="/hairstyles">Book your visit <FiArrowUpRight /></Link>
        </div>
        <div className="contact-details-grid" data-reveal="fade-right" style={{ "--reveal-delay": "120ms" }}>
          <a className="contact-detail-card" href="tel:0710307558">
            <span className="contact-icon"><FiPhone /></span>
            <span><small>Call or WhatsApp</small><strong>0710 307 558</strong></span>
            <FiArrowUpRight className="contact-arrow" />
          </a>
          <a className="contact-detail-card" href="mailto:luxehair@gmail.com">
            <span className="contact-icon"><FiMail /></span>
            <span><small>Email us</small><strong>luxehair@gmail.com</strong></span>
            <FiArrowUpRight className="contact-arrow" />
          </a>
          <div className="contact-detail-card">
            <span className="contact-icon"><FiCalendar /></span>
            <span><small>Find us</small><strong>Nairobi, Kenya</strong></span>
          </div>
          <div className="contact-detail-card">
            <span className="contact-icon"><FiClock /></span>
            <span><small>Opening hours</small><strong>Mon - Sat, 9 AM - 6 PM</strong></span>
          </div>
        </div>
      </section>
    </Layout>
  );
}

function HairstyleCard({ item, index = 0 }) {
  const [imageError, setImageError] = useState(false);
  const revealVariant = REVEAL_VARIANTS[index % REVEAL_VARIANTS.length];

  return (
    <article
      className="service-card"
      data-reveal={revealVariant}
      style={{ "--reveal-delay": `${(index % 3) * 90}ms` }}
    >
      <div className="service-image">
        {item.image && !imageError ? (
          <img
            src={item.image}
            alt={item.hairstyle_name}
            loading="lazy"
            onError={() => setImageError(true)}
          />
        ) : (
          <div className="placeholder-image" aria-label={`${item.hairstyle_name} image unavailable`}>
            <span>{(item.hairstyle_name || "S").charAt(0).toUpperCase()}</span>
          </div>
        )}
        <span className="service-image-category">{item.category_name || "Signature style"}</span>
      </div>
      <div className="card-body">
        <h3>{item.hairstyle_name}</h3>
        <p className="description">{item.description}</p>
        <div className="card-meta">
          <strong className="card-price">KES {Number(item.price).toLocaleString()}</strong>
          <span className="card-duration"><FiClock /> {item.duration_minutes} min</span>
        </div>
        <Link className="card-button" to={`/hairstyles/${item.id}`}>View & book <FiArrowUpRight /></Link>
      </div>
    </article>
  );
}

function Hairstyles({ bookingFlow = false }) {
  const [items, setItems] = useState([]);
  const [categories, setCategories] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("");
  const [sort, setSort] = useState("");

  useEffect(() => {
    api.get("/categories/").then(({ data }) => setCategories(data.results || data)).catch(() => {});
  }, []);
  useEffect(() => {
    const params = new URLSearchParams();
    if (search) params.set("search", search);
    if (category) params.set("category", category);
    if (sort) params.set("ordering", sort);
    setLoading(true);
    setLoadError("");
    api.get(`/hairstyles/?${params}`)
      .then(({ data }) => setItems(data.results || data))
      .catch(() => {
        setItems([]);
        setLoadError("We couldn't load hairstyles. Please try again shortly.");
      })
      .finally(() => setLoading(false));
  }, [search, category, sort]);

  return (
    <Layout>
      <section className="page-heading">
        <p className="eyebrow" data-reveal="fade-up">{bookingFlow ? "Book your visit" : "The menu"}</p>
        <h1 data-reveal="zoom-in" style={{ "--reveal-delay": "90ms" }}>{bookingFlow ? "Choose a style to get started" : "Find your perfect style"}</h1>
      </section>
      <section className="filter-bar" data-reveal="fade-up">
        <label><FiSearch /><input placeholder="Search hairstyles" value={search} onChange={(e) => setSearch(e.target.value)} /></label>
        <select value={category} onChange={(e) => setCategory(e.target.value)}><option value="">All categories</option>{categories.map((c) => <option key={c.id} value={c.id}>{c.category_name}</option>)}</select>
        <select value={sort} onChange={(e) => setSort(e.target.value)}><option value="">Sort by</option><option value="price">Price: low to high</option><option value="-price">Price: high to low</option></select>
      </section>
      {loading && <p className="catalog-message">Loading hairstyles...</p>}
      {loadError && <p className="catalog-message error-message">{loadError}</p>}
      {!loading && !loadError && items.length === 0 && <p className="catalog-message">No hairstyles match your search yet.</p>}
      {!loading && !loadError && items.length > 0 && <section className="service-grid list-grid">{items.map((item, index) => <HairstyleCard key={item.id} item={item} index={index} />)}</section>}
    </Layout>
  );
}

function Booking() {
  const { id } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [hairstyle, setHairstyle] = useState(null);
  const [stylists, setStylists] = useState([]);
  const [slots, setSlots] = useState([]);
  const [availabilityLoading, setAvailabilityLoading] = useState(false);
  const [date, setDate] = useState("");
  const [stylist, setStylist] = useState("");
  const [time, setTime] = useState("");
  const [paymentPhone, setPaymentPhone] = useState(user?.phone_number || "");
  const [depositAmount, setDepositAmount] = useState("");

  useEffect(() => {
    api.get(`/hairstyles/${id}/`).then(({ data }) => setHairstyle(data));
    api.get("/stylists/").then(({ data }) => setStylists(data.results || data));
  }, [id]);
  useEffect(() => {
    if (!date || !stylist) return undefined;
    const controller = new AbortController();
    api.get("/availability/", {
      params: { date, stylist_id: stylist, hairstyle_id: id },
      signal: controller.signal,
    })
      .then(({ data }) => setSlots(data.slots))
      .catch((error) => {
        if (error.code === "ERR_CANCELED") return;
        setSlots([]);
        showError(error, "Unable to load available times.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setAvailabilityLoading(false);
      });
    return () => controller.abort();
  }, [date, stylist, id]);

  if (!user) return <Navigate to="/login" state={{ from: `/hairstyles/${id}` }} />;

  const submit = async () => {
    if (!date || !stylist || !time || !slots.includes(time)) {
      await Swal.fire({
        icon: "warning",
        title: "Choose an available appointment time",
        text: "Select a stylist, date, and current available time before continuing.",
        confirmButtonColor: "#75445f",
      });
      return;
    }
    const maximumDeposit = Math.round(Number(hairstyle.price));
    const selectedDeposit = Number(depositAmount);
    if (!Number.isInteger(selectedDeposit) || selectedDeposit < 1 || selectedDeposit > maximumDeposit) {
      await Swal.fire({
        icon: "warning",
        title: "Enter a valid deposit amount",
        text: `Choose a whole KES amount from 1 to ${maximumDeposit.toLocaleString()}.`,
        confirmButtonColor: "#75445f",
      });
      return;
    }
    if (!paymentPhone.trim()) {
      await Swal.fire({
        icon: "warning",
        title: "Enter an M-Pesa number",
        text: "We’ll send the deposit prompt to this number.",
        confirmButtonColor: "#75445f",
      });
      return;
    }
    try {
      const { data } = await api.post("/appointments/", {
        hairstyle: id,
        stylist,
        appointment_date: date,
        start_time: time,
        customer_notes: "",
        requested_deposit_amount: selectedDeposit,
        payment_phone_number: paymentPhone.trim(),
      });
      const payment = data.mpesa_payment;
      await Swal.fire({
        icon: payment?.status === "pending" ? "info" : "warning",
        title: payment?.status === "pending" ? "M-Pesa prompt sent" : "Booking saved",
        text: payment?.detail || "Your booking is saved. Check its payment status from your dashboard.",
        confirmButtonColor: "#75445f",
        ...(payment?.status === "pending"
          ? { customClass: { popup: "swal2-payment-alert" } }
          : {}),
      });
      navigate("/dashboard");
    } catch (error) {
      showError(error, "Unable to complete your booking.");
      api.get("/availability/", { params: { date, stylist_id: stylist, hairstyle_id: id } })
        .then(({ data }) => setSlots(data.slots))
        .catch((refreshError) => showError(refreshError, "Unable to refresh available times."));
    }
  };

  return (
    <Layout>
      {hairstyle && (
        <section className="booking-layout">
          <div className="booking-summary">
            {hairstyle.image ? <img src={hairstyle.image} alt={hairstyle.hairstyle_name} /> : <div className="placeholder-image"><span>{hairstyle.hairstyle_name[0]}</span></div>}
            <p className="category">{hairstyle.category_name}</p><h1>{hairstyle.hairstyle_name}</h1><p>{hairstyle.description}</p>
            <div className="price"><strong>KES {Number(hairstyle.price).toLocaleString()}</strong><span><FiClock /> {hairstyle.duration_minutes} min</span></div>
          </div>
          <div className="booking-form">
            <p className="eyebrow">Reserve your visit</p><h2>Choose a time</h2>
            <label>Stylist<select value={stylist} onChange={(e) => { setStylist(e.target.value); setTime(""); setSlots([]); setAvailabilityLoading(Boolean(date && e.target.value)); }}><option value="">Select stylist</option>{stylists.map((s) => <option key={s.id} value={s.id}>{s.full_name}</option>)}</select></label>
            <label><span><FiCalendar /> Date</span><input type="date" min={new Date().toISOString().split("T")[0]} value={date} onChange={(e) => { setDate(e.target.value); setTime(""); setSlots([]); setAvailabilityLoading(Boolean(stylist && e.target.value)); }} /></label>
            {availabilityLoading && <p className="muted">Checking available times...</p>}
            <div className="slots">{slots.map((slot) => <button type="button" key={slot} className={time === slot ? "selected" : ""} onClick={() => setTime(slot)}>{slot}</button>)}</div>
            {date && stylist && !availabilityLoading && slots.length === 0 && <p className="muted">No available times for this selection.</p>}
            <label>M-Pesa phone number<input type="tel" autoComplete="tel" value={paymentPhone} onChange={(event) => setPaymentPhone(event.target.value)} placeholder="07xx xxx xxx or 2547xx xxx xxx" required /></label>
            <label>
              Deposit amount (KES)
              <input
                type="number"
                min="1"
                max={Math.round(Number(hairstyle.price))}
                step="1"
                value={depositAmount}
                onChange={(event) => setDepositAmount(event.target.value)}
                placeholder={`1 - ${Math.round(Number(hairstyle.price)).toLocaleString()}`}
                required
              />
            </label>
            <div className="booking-deposit-breakdown">
              <span>Deposit due now<strong>KES {depositAmount ? Number(depositAmount).toLocaleString() : "—"}</strong></span>
              <span>Balance due at salon<strong>KES {Math.max(Number(hairstyle.price) - Number(depositAmount || 0), 0).toLocaleString()}</strong></span>
            </div>
            <button className="primary-button full" onClick={submit}>Book and pay deposit</button>
          </div>
        </section>
      )}
    </Layout>
  );
}

function AuthPage({ registerPage }) {
  const { login, loginWithGoogle } = useAuth();
  const navigate = useNavigate();
  const { register, handleSubmit } = useForm();
  const [error, setError] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [activeBackground, setActiveBackground] = useState(0);
  const googleClientId = import.meta.env.VITE_GOOGLE_CLIENT_ID?.trim() || "";

  useEffect(() => {
    const intervalId = window.setInterval(() => {
      setActiveBackground((current) => (current + 1) % AUTH_BACKGROUND_IMAGES.length);
    }, 5000);
    return () => window.clearInterval(intervalId);
  }, []);

  const submit = async (values) => {
    try {
      if (registerPage) await api.post("/auth/register/", values);
      const loggedInUser = await login(values.email, values.password);
      if (loggedInUser.role === "admin") navigate("/admin");
      else navigate("/");
    } catch (e) {
      setError(getErrorMessage(e, "Unable to process request."));
    }
  };

  const submitGoogleAuth = async (credential) => {
    setError("");
    try {
      const loggedInUser = await loginWithGoogle(credential);
      navigate(loggedInUser.role === "admin" ? "/admin" : "/");
    } catch (e) {
      setError(getErrorMessage(e, "Unable to authenticate with Google."));
    }
  };

  return (
    <Layout><section className="auth-layout">
      {AUTH_BACKGROUND_IMAGES.map((image, index) => (
        <div
          key={image}
          className={`auth-background-image${index === activeBackground ? " active" : ""}`}
          style={{ backgroundImage: `url("${image}")` }}
          aria-hidden="true"
        />
      ))}
      <div className="auth-background-overlay" aria-hidden="true" />
      <form className="auth-card" onSubmit={handleSubmit(submit)}>
      <p className="eyebrow">{registerPage ? "Join Luxe" : "Welcome back"}</p><h1>{registerPage ? "Create your account" : "Customer login"}</h1>
      {registerPage && <><label>Full name<input {...register("full_name", { required: true })} /></label><label>Phone number<input {...register("phone_number", { required: true })} /></label></>}
      <label>Email address<input type="email" {...register("email", { required: true })} /></label>
      <label>Password
        <span className="password-input-wrap">
          <input type={showPassword ? "text" : "password"} {...register("password", { required: true })} />
          <button
            type="button"
            className="password-toggle"
            aria-label={showPassword ? "Hide password" : "Show password"}
            aria-pressed={showPassword}
            onClick={() => setShowPassword((visible) => !visible)}
          >
            {showPassword ? <FiEyeOff aria-hidden="true" /> : <FiEye aria-hidden="true" />}
          </button>
        </span>
      </label>
      {!registerPage && (
        <p className="auth-forgot-link"><Link to="/forgot-password">Forgot password?</Link></p>
      )}
      {registerPage && <label>Confirm password
        <span className="password-input-wrap">
          <input type={showConfirmPassword ? "text" : "password"} {...register("confirm_password", { required: true })} />
          <button
            type="button"
            className="password-toggle"
            aria-label={showConfirmPassword ? "Hide confirmation password" : "Show confirmation password"}
            aria-pressed={showConfirmPassword}
            onClick={() => setShowConfirmPassword((visible) => !visible)}
          >
            {showConfirmPassword ? <FiEyeOff aria-hidden="true" /> : <FiEye aria-hidden="true" />}
          </button>
        </span>
      </label>}
      {error && <p className="form-message">{error}</p>}
      <button className="primary-button full">{registerPage ? "Register" : "Login"}</button>
      <div className="auth-divider"><span>or</span></div>
      {googleClientId ? (
        <div className="google-login-container">
          <GoogleAuthButton
            text={registerPage ? "signup_with" : "signin_with"}
            onCredential={(credential) => void submitGoogleAuth(credential)}
            onError={() => setError("Google authentication could not be completed. Please try again.")}
          />
        </div>
      ) : (
        <div className="google-auth-unconfigured">
          <button className="google-auth-button" type="button" disabled>
            <FcGoogle aria-hidden="true" /> {registerPage ? "Sign up with Google" : "Sign in with Google"}
          </button>
          <p>Google authentication needs a Google OAuth client ID in the frontend and backend environment.</p>
        </div>
      )}
      <p className="auth-switch">{registerPage ? "Already have an account?" : "New to Luxe?"} <Link to={registerPage ? "/login" : "/register"}>{registerPage ? "Login" : "Register"}</Link></p>
      </form>
    </section></Layout>
  );
}

function PasswordResetPage({ confirm }) {
  const { uid, token } = useParams();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showNewPassword, setShowNewPassword] = useState(false);
  const [showConfirmPassword, setShowConfirmPassword] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [countdownSeconds, setCountdownSeconds] = useState(null);
  const [isRequestingReset, setIsRequestingReset] = useState(false);
  const resetRequestInProgress = useRef(false);

  useEffect(() => {
    if (countdownSeconds === null || countdownSeconds <= 0) return undefined;
    const timeoutId = window.setTimeout(() => {
      setCountdownSeconds((remaining) => (
        remaining === null ? null : Math.max(remaining - 1, 0)
      ));
    }, 1000);
    return () => window.clearTimeout(timeoutId);
  }, [countdownSeconds]);

  const requestResetLink = async () => {
    if (resetRequestInProgress.current) return;
    resetRequestInProgress.current = true;
    setIsRequestingReset(true);
    setError("");
    setNotice("");
    try {
      const { data } = await api.post("/auth/password-reset/", { email });
      setNotice(data.detail);
      setCountdownSeconds(300);
    } catch (requestError) {
      setError(getErrorMessage(requestError, "Unable to reset your password."));
    } finally {
      resetRequestInProgress.current = false;
      setIsRequestingReset(false);
    }
  };

  const submit = async (event) => {
    event.preventDefault();
    if (!confirm) {
      await requestResetLink();
      return;
    }
    setError("");
    setNotice("");
    try {
      await api.post("/auth/password-reset/confirm/", {
        uid,
        token,
        new_password: newPassword,
        confirm_password: confirmPassword,
      });
      await Swal.fire({
        icon: "success",
        title: "Password updated",
        text: "Your password has been reset. You can now sign in.",
        confirmButtonColor: "#75445f",
      });
      navigate("/login");
    } catch (requestError) {
      setError(getErrorMessage(requestError, "Unable to reset your password."));
    }
  };
  const countdownLabel = countdownSeconds === null
    ? ""
    : `${String(Math.floor(countdownSeconds / 60)).padStart(2, "0")}:${String(countdownSeconds % 60).padStart(2, "0")}`;

  return (
    <Layout>
      <section className="auth-layout">
        <div
          className="auth-background-image active"
          style={{ backgroundImage: `url("${authSalon}")` }}
          aria-hidden="true"
        />
        <div className="auth-background-overlay" aria-hidden="true" />
        <form className="auth-card" onSubmit={submit}>
          <p className="eyebrow">{confirm ? "Secure your account" : "Account recovery"}</p>
          <h1>{confirm ? "Choose a new password" : "Forgot your password?"}</h1>
          <p>
            {confirm
              ? "Enter a new password for your account."
              : "Enter your account email and we’ll send you a password reset link if it’s registered."}
          </p>
          {confirm ? (
            <>
              <label>New password
                <span className="password-input-wrap">
                  <input
                    type={showNewPassword ? "text" : "password"}
                    autoComplete="new-password"
                    value={newPassword}
                    onChange={(event) => setNewPassword(event.target.value)}
                    required
                  />
                  <button
                    type="button"
                    className="password-toggle"
                    aria-label={showNewPassword ? "Hide new password" : "Show new password"}
                    aria-pressed={showNewPassword}
                    onClick={() => setShowNewPassword((visible) => !visible)}
                  >
                    {showNewPassword ? <FiEyeOff aria-hidden="true" /> : <FiEye aria-hidden="true" />}
                  </button>
                </span>
              </label>
              <label>Confirm new password
                <span className="password-input-wrap">
                  <input
                    type={showConfirmPassword ? "text" : "password"}
                    autoComplete="new-password"
                    value={confirmPassword}
                    onChange={(event) => setConfirmPassword(event.target.value)}
                    required
                  />
                  <button
                    type="button"
                    className="password-toggle"
                    aria-label={showConfirmPassword ? "Hide confirmation password" : "Show confirmation password"}
                    aria-pressed={showConfirmPassword}
                    onClick={() => setShowConfirmPassword((visible) => !visible)}
                  >
                    {showConfirmPassword ? <FiEyeOff aria-hidden="true" /> : <FiEye aria-hidden="true" />}
                  </button>
                </span>
              </label>
            </>
          ) : (
            <label>Email address
              <input
                type="email"
                autoComplete="email"
                value={email}
                onChange={(event) => setEmail(event.target.value)}
                required
              />
            </label>
          )}
          {error && <p className="form-message" role="alert">{error}</p>}
          {notice && <p className="form-message password-reset-notice" role="status">{notice}</p>}
          {confirm && <button className="primary-button full">Reset password</button>}
          {!confirm && countdownSeconds === null && (
            <button className="primary-button full" disabled={isRequestingReset}>
              {isRequestingReset ? "Sending..." : "Send reset link"}
            </button>
          )}
          {!confirm && countdownSeconds !== null && (
            <div className="password-reset-countdown">
              <p role="status" aria-live="polite">
                {countdownSeconds > 0
                  ? <>Your reset link expires in <strong>{countdownLabel}</strong>. You can request another when it expires.</>
                  : "Your password reset link has expired. Request a new link to continue."}
              </p>
              <button
                type="button"
                className="primary-button full"
                disabled={isRequestingReset || countdownSeconds > 0}
                onClick={() => void requestResetLink()}
              >
                {isRequestingReset ? "Sending..." : "Resend reset link"}
              </button>
            </div>
          )}
          <p className="auth-switch"><Link to="/login">Back to login</Link></p>
        </form>
      </section>
    </Layout>
  );
}

function GoogleAuthButton({ text, onCredential, onError }) {
  const { clientId, scriptLoadedSuccessfully } = useGoogleOAuth();
  const buttonRef = useRef(null);
  const onCredentialRef = useRef(onCredential);
  const onErrorRef = useRef(onError);

  useEffect(() => {
    onCredentialRef.current = onCredential;
    onErrorRef.current = onError;
  }, [onCredential, onError]);

  useEffect(() => {
    const button = buttonRef.current;
    if (!scriptLoadedSuccessfully || !window.google?.accounts?.id || !button) return;

    const handler = (response) => {
      if (response?.credential) onCredentialRef.current(response.credential);
      else onErrorRef.current();
    };
    activeGoogleCredentialHandler = handler;

    if (initializedGoogleClientId !== clientId) {
      window.google.accounts.id.initialize({
        client_id: clientId,
        callback: (response) => activeGoogleCredentialHandler?.(response),
      });
      initializedGoogleClientId = clientId;
    }

    window.google.accounts.id.renderButton(button, {
      type: "standard",
      theme: "outline",
      size: "large",
      text,
      shape: "rectangular",
      width: 240,
    });

    return () => {
      if (activeGoogleCredentialHandler === handler) activeGoogleCredentialHandler = null;
      button.replaceChildren();
    };
  }, [clientId, scriptLoadedSuccessfully, text]);

  return <div ref={buttonRef} />;
}

function CustomerAppointmentCard({ item, onCancel, onPayDeposit, onSubmitDepositProof, onArchive, onEdit }) {
  const revealVariant = REVEAL_VARIANTS[item.id % REVEAL_VARIANTS.length];
  const [proofFormOpen, setProofFormOpen] = useState(false);
  const [proofFormError, setProofFormError] = useState("");

  const submitProof = async (event) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const formData = new FormData(formElement);
    const screenshot = formData.get("screenshot");
    if (!String(formData.get("transaction_code") || "").trim() && !screenshot?.size) {
      setProofFormError("Enter the M-Pesa transaction code or attach a screenshot.");
      return;
    }
    if (screenshot?.size > 5 * 1024 * 1024) {
      setProofFormError("The screenshot must be 5 MB or smaller.");
      return;
    }
    if (!screenshot?.size) formData.delete("screenshot");
    if (await onSubmitDepositProof(item, formData)) {
      formElement.reset();
      setProofFormOpen(false);
      setProofFormError("");
    }
  };
  const canSubmitProof = item.booking_status === "pending"
    && item.deposit_status !== "paid"
    && item.deposit_proof?.status !== "pending";

  return (
    <article
      className={`appointment-card customer-appointment-card ${item.booking_status}`}
      data-reveal={revealVariant}
      style={{ "--reveal-delay": `${(item.id % 3) * 70}ms` }}
    >
      <div className="customer-appointment-main">
        <div className="appointment-card-heading">
          <span className={statusClass(item.booking_status)}>{statusLabel(item.booking_status)}</span>
          <span className="appointment-reference">Booking #{item.id}</span>
        </div>
        <h3>{item.hairstyle_name}</h3>
        <p className="appointment-stylist"><FiScissors /> with {item.stylist_name}</p>
        <small className="appointment-deposit">
          Deposit: KES {Number(item.deposit_amount).toLocaleString()} · {depositStatusLabel(item.deposit_status)}
        </small>
        <small className={`appointment-deposit${item.is_fully_paid ? " payment-complete" : ""}`}>
          {item.is_fully_paid
            ? `Paid in full: KES ${Number(item.total_price).toLocaleString()}`
            : `Balance due at salon: KES ${Number(item.balance_due_amount ?? Math.max(Number(item.total_price) - Number(item.deposit_amount), 0)).toLocaleString()}`}
        </small>
        {item.is_fully_paid && item.balance_paid_at && (
          <small className="customer-balance-paid-at">
            Remaining balance received {formatPaymentDateTime(item.balance_paid_at)}
          </small>
        )}
        {item.deposit_status === "failed" && (
          <small className="payment-retry-hint">
            {item.deposit_status_detail || "M-Pesa did not complete this payment. Check the details and retry your deposit."}
          </small>
        )}
        {item.deposit_status === "pending" && (
          <small className="payment-retry-hint">Complete the prompt on your phone. Payment status refreshes automatically.</small>
        )}
        {item.booking_status === "pending" && item.deposit_status === "expired" && (
          <small className="payment-retry-hint">
            {item.deposit_status_detail || "The payment window expired. Choose another appointment time to continue."}
          </small>
        )}
        {item.deposit_receipt_number && (
          <small className="appointment-deposit">M-Pesa receipt: {item.deposit_receipt_number}</small>
        )}
        {item.deposit_proof && (
          <div className="customer-proof-status">
            <small>Payment proof: {proofStatusLabel(item.deposit_proof.status)}</small>
            {item.deposit_proof.transaction_code && (
              <small>Submitted code: {item.deposit_proof.transaction_code}</small>
            )}
            {item.deposit_proof.review_note && <small>{item.deposit_proof.review_note}</small>}
          </div>
        )}
        {item.cancellation_reason && <small className="cancellation-reason">{cancellationReasonLabel(item.cancellation_reason)}</small>}
        {item.refund_request && (
          <div className={`customer-refund-status refund-${item.refund_request.status}`}>
            <strong>Deposit refund: {refundStatusLabel(item.refund_request.status)}</strong>
            <small>
              {item.refund_request.status === "pending" && "The salon will review this request. No money is transferred automatically."}
              {item.refund_request.status === "approved" && "The salon has approved the refund and will record it after the M-Pesa transfer."}
              {item.refund_request.status === "declined" && "The refund request was declined; no refund was recorded."}
              {item.refund_request.status === "refunded" && `KES ${Number(item.refund_request.amount_refunded).toLocaleString()} was refunded.`}
            </small>
            {item.refund_request.refund_reference && (
              <small>M-Pesa refund reference: {item.refund_request.refund_reference}</small>
            )}
            {item.refund_request.admin_note && (
              <small>Salon note: {item.refund_request.admin_note}</small>
            )}
          </div>
        )}
      </div>
      <div className="customer-appointment-schedule">
        <span><FiCalendar /> {new Date(`${item.appointment_date}T00:00:00`).toLocaleDateString("en-KE", { day: "numeric", month: "short", year: "numeric" })}</span>
        <span><FiClock /> {item.start_time.slice(0, 5)}</span>
      </div>
      <div className="customer-appointment-actions">
        <strong>KES {Number(item.total_price).toLocaleString()}</strong>
        {item.can_edit && (
          <button type="button" className="edit-button" onClick={() => onEdit(item)}>
            <FiEdit2 aria-hidden="true" /> Edit appointment
          </button>
        )}
        {item.booking_status === "pending" && ["unpaid", "failed"].includes(item.deposit_status) && (
          <button className="primary-button" onClick={() => onPayDeposit(item)}>
            {item.deposit_status === "failed" ? "Retry deposit" : "Pay deposit"}
          </button>
        )}
        {item.booking_status === "pending" && item.deposit_status === "expired" && (
          <Link className="payment-rebook-button" to="/hairstyles">Choose another time</Link>
        )}
        {canSubmitProof && (
          <button type="button" className="edit-button" onClick={() => setProofFormOpen((open) => !open)}>
            {item.deposit_proof?.status === "rejected" ? "Resubmit payment proof" : "Submit payment proof"}
          </button>
        )}
        {["pending", "confirmed"].includes(item.booking_status) && (
          <button className="cancel-booking-button" onClick={() => onCancel(item)}>Cancel booking</button>
        )}
        {item.booking_status === "cancelled" && (
          item.refund_request && ["pending", "approved"].includes(item.refund_request.status)
            ? <small className="refund-archive-hint">Keep this booking visible until the refund request is resolved.</small>
            : <button type="button" className="delete-cancelled-booking-button" onClick={() => onArchive(item)}>
              <FiTrash2 aria-hidden="true" /> Remove from my list
            </button>
        )}
      </div>
      {proofFormOpen && canSubmitProof && (
        <form className="deposit-proof-form" onSubmit={submitProof}>
          <strong>Submit your M-Pesa payment proof</strong>
          <small>Enter the transaction code, attach a screenshot, or provide both. Admin review is required before confirmation.</small>
          <label>
            Amount paid (KES)
            <input name="amount_paid" type="number" min="1" max={Number(item.total_price)} step="1" defaultValue={item.deposit_amount} required />
          </label>
          <label>
            M-Pesa transaction code
            <input name="transaction_code" maxLength="32" autoCapitalize="characters" placeholder="e.g. QWE1234567" />
          </label>
          <label>
            Screenshot (JPG, PNG, or WebP; up to 5 MB)
            <input name="screenshot" type="file" accept="image/jpeg,image/png,image/webp" />
          </label>
          {proofFormError && <small className="proof-form-error">{proofFormError}</small>}
          <div className="deposit-proof-form-actions">
            <button type="submit" className="primary-button">Send for admin review</button>
            <button type="button" className="edit-button" onClick={() => setProofFormOpen(false)}>Cancel</button>
          </div>
        </form>
      )}
    </article>
  );
}

function CustomerAppointmentEditModal({ appointment, onClose, onSaved }) {
  const [hairstyles, setHairstyles] = useState([]);
  const [hairstylesLoading, setHairstylesLoading] = useState(true);
  const [hairstyleId, setHairstyleId] = useState(String(appointment.hairstyle));
  const [date, setDate] = useState(appointment.appointment_date);
  const [time, setTime] = useState(appointment.start_time.slice(0, 5));
  const [availabilityResult, setAvailabilityResult] = useState({ key: "", slots: [], error: "" });
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let active = true;
    fetchAllResults("/hairstyles/")
      .then((items) => {
        if (active) setHairstyles(items);
      })
      .catch((error) => {
        if (active) showError(error, "Unable to load available hairstyles.");
      })
      .finally(() => {
        if (active) setHairstylesLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const currentHairstyle = {
    id: appointment.hairstyle,
    hairstyle_name: appointment.hairstyle_name,
    price: appointment.total_price,
    is_available: false,
  };
  const hairstyleOptions = hairstyles.some((item) => String(item.id) === String(appointment.hairstyle))
    ? hairstyles
    : [...hairstyles, currentHairstyle];
  const selectedHairstyle = hairstyleOptions.find((item) => String(item.id) === hairstyleId);
  const availabilityKey = `${appointment.id}:${date}:${hairstyleId}:${appointment.stylist}`;
  const canCheckAvailability = Boolean(
    !hairstylesLoading && date && appointment.stylist && selectedHairstyle?.is_available,
  );

  useEffect(() => {
    if (!canCheckAvailability || availabilityResult.key === availabilityKey) return undefined;

    const controller = new AbortController();
    api.get("/availability/", {
      params: {
        date,
        stylist_id: appointment.stylist,
        hairstyle_id: hairstyleId,
        appointment_id: appointment.id,
      },
      signal: controller.signal,
    })
      .then(({ data }) => setAvailabilityResult({ key: availabilityKey, slots: data.slots, error: "" }))
      .catch((error) => {
        if (error.code === "ERR_CANCELED") return;
        setAvailabilityResult({
          key: availabilityKey,
          slots: [],
          error: getErrorMessage(error, "Unable to load available times."),
        });
      });
    return () => controller.abort();
  }, [appointment.id, appointment.stylist, availabilityKey, availabilityResult.key, canCheckAvailability, date, hairstyleId]);

  const availabilityLoading = canCheckAvailability && availabilityResult.key !== availabilityKey;
  const slots = availabilityResult.key === availabilityKey ? availabilityResult.slots : [];
  const unavailableHairstyle = !hairstylesLoading && !selectedHairstyle?.is_available;
  const availabilityError = unavailableHairstyle
    ? "This hairstyle is no longer available. Choose an available style to continue."
    : availabilityResult.key === availabilityKey ? availabilityResult.error : "";
  const hasDepositRecord = appointment.deposit_status === "paid"
    || appointment.deposit_status === "review"
    || Boolean(appointment.deposit_proof);
  const depositAmountToDisplay = hasDepositRecord
    ? Number(
      appointment.deposit_paid_amount
      ?? appointment.deposit_proof?.amount_paid
      ?? appointment.deposit_amount,
    )
    : Math.min(Number(appointment.deposit_amount), Math.round(Number(selectedHairstyle?.price ?? 0)));

  const submit = async (event) => {
    event.preventDefault();
    if (!selectedHairstyle?.is_available || !slots.includes(time)) return;
    setSaving(true);
    try {
      const { data: updated } = await api.patch(`/appointments/${appointment.id}/`, {
        hairstyle: Number(hairstyleId),
        appointment_date: date,
        start_time: time,
      });
      onSaved(updated);
    } catch (error) {
      showError(error, "Unable to update your appointment.");
    } finally {
      setSaving(false);
    }
  };

  const [minimumDate] = useState(() => {
    const today = new Date();
    return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  });
  return (
    <div className="appointment-edit-backdrop" onMouseDown={(event) => {
      if (event.target === event.currentTarget && !saving) onClose();
    }}>
      <section
        className="appointment-edit-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="appointment-edit-title"
      >
        <div className="appointment-edit-heading">
          <div>
            <p className="eyebrow">Update your booking</p>
            <h2 id="appointment-edit-title">Edit appointment</h2>
            <p>Keep your stylist and choose an available style, date, and time. Confirmed bookings return to pending for admin approval.</p>
          </div>
          <button type="button" className="appointment-edit-close" aria-label="Close" onClick={onClose} disabled={saving}>
            <FiX aria-hidden="true" />
          </button>
        </div>
        <form className="appointment-edit-form" onSubmit={submit}>
          <label>
            Hairstyle
            <select
              value={hairstyleId}
              onChange={(event) => {
                setHairstyleId(event.target.value);
                setTime("");
              }}
              disabled={hairstylesLoading}
              required
            >
              {hairstylesLoading && <option value={hairstyleId}>Loading hairstyles...</option>}
              {!hairstylesLoading && hairstyleOptions.map((item) => (
                <option key={item.id} value={item.id} disabled={!item.is_available}>
                  {item.hairstyle_name}{item.is_available ? ` · KES ${Number(item.price).toLocaleString()}` : " · Currently unavailable"}
                </option>
              ))}
            </select>
          </label>
          <label>
            Appointment date
            <input
              type="date"
              min={minimumDate}
              value={date}
              onChange={(event) => {
                setDate(event.target.value);
                setTime("");
              }}
              required
            />
          </label>
          <div className="appointment-edit-time-field">
            <span>Available times</span>
            {availabilityLoading && <small>Checking this stylist's schedule...</small>}
            {!availabilityLoading && availabilityError && <small className="appointment-edit-error">{availabilityError}</small>}
            {!availabilityLoading && !availabilityError && slots.length > 0 && (
              <div className="appointment-edit-slots">
                {slots.map((slot) => (
                  <button
                    type="button"
                    key={slot}
                    className={time === slot ? "selected" : ""}
                    aria-pressed={time === slot}
                    onClick={() => setTime(slot)}
                  >
                    {slot}
                  </button>
                ))}
              </div>
            )}
            {!availabilityLoading && !availabilityError && !slots.length && (
              <small>No available times for this date and hairstyle.</small>
            )}
          </div>
          {selectedHairstyle && (
            <p className="appointment-edit-deposit">
              {hasDepositRecord
                ? `Your recorded deposit remains KES ${depositAmountToDisplay.toLocaleString()}.`
                : `Your deposit request will be KES ${depositAmountToDisplay.toLocaleString()}.`}
              {!hasDepositRecord && depositAmountToDisplay < Number(appointment.deposit_amount)
                ? " It has been adjusted to match the new service price."
                : ""}
            </p>
          )}
          <div className="appointment-edit-actions">
            <button type="button" className="edit-button" onClick={onClose} disabled={saving}>Keep current booking</button>
            <button
              type="submit"
              className="primary-button"
              disabled={saving || availabilityLoading || !selectedHairstyle?.is_available || !slots.includes(time)}
            >
              {saving ? "Saving changes..." : "Save appointment"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}

function paginateAppointments(appointments, requestedPage) {
  const pageCount = Math.max(1, Math.ceil(appointments.length / APPOINTMENT_PAGE_SIZE));
  const page = Math.min(requestedPage, pageCount);
  const startIndex = (page - 1) * APPOINTMENT_PAGE_SIZE;
  return {
    items: appointments.slice(startIndex, startIndex + APPOINTMENT_PAGE_SIZE),
    page,
    pageCount,
  };
}

function AppointmentPagination({ label, page, pageCount, totalItems, onPageChange }) {
  if (pageCount <= 1) return null;
  const firstItem = (page - 1) * APPOINTMENT_PAGE_SIZE + 1;
  const lastItem = Math.min(page * APPOINTMENT_PAGE_SIZE, totalItems);

  return (
    <nav className="appointment-pagination" aria-label={`${label} pagination`}>
      <button
        type="button"
        disabled={page === 1}
        onClick={() => onPageChange(page - 1)}
      >
        Previous
      </button>
      <span>Showing {firstItem}-{lastItem} of {totalItems} · Page {page} of {pageCount}</span>
      <button
        type="button"
        disabled={page === pageCount}
        onClick={() => onPageChange(page + 1)}
      >
        Next
      </button>
    </nav>
  );
}

function Dashboard() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [appointments, setAppointments] = useState([]);
  const observedDepositStatuses = useRef(new Map());
  const [editingAppointment, setEditingAppointment] = useState(null);
  const [appointmentPages, setAppointmentPages] = useState({
    upcoming: 1,
    completed: 1,
    cancelled: 1,
  });
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    if (!user) return;
    fetchAllResults("/appointments/")
      .then((items) => {
        observedDepositStatuses.current = new Map(
          items.map((item) => [item.id, item.deposit_status]),
        );
        setAppointments(items);
        const recentFailure = items.find((item) => (
          item.deposit_status === "failed" && isRecentDepositFailure(item)
        ));
        if (recentFailure) showDepositFailureAlert(recentFailure);
      })
      .catch((error) => showError(error, "Unable to load your appointments."))
      .finally(() => setLoading(false));
  }, [user]);
  const hasPendingPayment = appointments.some((item) => item.deposit_status === "pending");
  useEffect(() => {
    if (!hasPendingPayment) return undefined;
    let refreshing = false;
    const refreshPaymentStatuses = async () => {
      if (refreshing) return;
      refreshing = true;
      try {
        const items = await fetchAllResults("/appointments/");
        const newlyFailedPayment = items.find((item) => (
          item.deposit_status === "failed"
          && observedDepositStatuses.current.get(item.id) === "pending"
        ));
        observedDepositStatuses.current = new Map(
          items.map((item) => [item.id, item.deposit_status]),
        );
        setAppointments(items);
        if (newlyFailedPayment) await showDepositFailureAlert(newlyFailedPayment);
      } catch (error) {
        showError(error, "Unable to refresh M-Pesa payment status.");
      } finally {
        refreshing = false;
      }
    };
    const intervalId = window.setInterval(() => {
      refreshPaymentStatuses();
    }, 5000);
    return () => window.clearInterval(intervalId);
  }, [hasPendingPayment]);
  if (!user) return <Navigate to="/login" />;
  const payDeposit = async (appointment) => {
    const result = await Swal.fire({
      icon: "question",
      title: appointment.deposit_status === "failed" ? "Retry deposit" : "Pay deposit",
      text: `A new M-Pesa prompt for KES ${Number(appointment.deposit_amount).toLocaleString()} will be sent to this number. Enter the correct PIN on your phone.`,
      input: "tel",
      inputValue: appointment.deposit_phone_number || user.phone_number || "",
      inputPlaceholder: "07xx xxx xxx or 2547xx xxx xxx",
      inputValidator: (value) => value?.trim() ? undefined : "Enter an M-Pesa phone number.",
      showCancelButton: true,
      confirmButtonText: "Send M-Pesa prompt",
      confirmButtonColor: "#75445f",
      cancelButtonColor: "#706762",
    });
    if (!result.isConfirmed) return;
    try {
      const { data } = await api.post(
        `/appointments/${appointment.id}/initiate-mpesa-payment/`,
        { phone_number: result.value.trim() },
      );
      const payment = data.mpesa_payment;
      if (payment.status === "slot_unavailable") {
        fetchAllResults("/appointments/")
          .then(setAppointments)
          .catch((error) => showError(error, "Unable to refresh your appointments."));
        const rebook = await Swal.fire({
          icon: "warning",
          title: "That appointment time is no longer available",
          text: payment.detail,
          showCancelButton: true,
          confirmButtonText: "Choose another time",
          cancelButtonText: "Close",
          confirmButtonColor: "#75445f",
        });
        if (rebook.isConfirmed) navigate("/hairstyles");
        return;
      }
      if (["pending", "failed", "review", "paid"].includes(payment.status)) {
        observedDepositStatuses.current.set(appointment.id, payment.status);
        setAppointments((items) => items.map((item) => item.id === appointment.id
          ? { ...item, deposit_status: payment.status }
          : item));
      }
      toast.fire({
        icon: payment.status === "pending" ? "info" : "warning",
        title: payment.detail,
      });
    } catch (error) {
      showError(error, "Unable to start M-Pesa deposit payment.");
    }
  };
  const submitDepositProof = async (appointment, formData) => {
    try {
      const { data: updated } = await api.post(
        `/appointments/${appointment.id}/submit-deposit-proof/`,
        formData,
      );
      setAppointments((items) => items.map((item) => item.id === updated.id ? updated : item));
      toast.fire({ icon: "success", title: "Payment proof sent for admin review" });
      return true;
    } catch (error) {
      showError(error, "Unable to submit payment proof.");
      return false;
    }
  };
  const cancel = async (appointment) => {
    const hasDepositEvidence = ["paid", "review", "pending"].includes(appointment.deposit_status)
      || ["pending", "verified"].includes(appointment.deposit_proof?.status);
    const result = await Swal.fire({
      icon: "warning",
      title: "Why are you cancelling?",
      text: hasDepositEvidence
        ? "Cancelling will not automatically return your deposit. A refund request will be sent to the salon for review; this does not confirm payment or transfer any money."
        : "Please choose a reason before confirming cancellation. If you submitted payment proof, it will remain available for the salon to review.",
      input: "select",
      inputOptions: {
        schedule_change: "My schedule changed",
        personal: "Personal or family matter",
        wrong_time: "I selected the wrong date or time",
        service_change: "I want a different service",
        no_longer_needed: "I no longer need the appointment",
        other: "Other",
      },
      inputPlaceholder: "Select a cancellation reason",
      inputValidator: (value) => value ? undefined : "Please select a cancellation reason.",
      showCancelButton: true,
      confirmButtonText: "Yes, cancel it",
      confirmButtonColor: "#b6424a",
      cancelButtonColor: "#706762",
    });
    if (!result.isConfirmed) return;
    try {
      const { data: updated } = await api.patch(`/appointments/${appointment.id}/cancel/`, {
        cancellation_reason: result.value,
      });
      setAppointments((items) => items.map((item) => item.id === appointment.id ? updated : item));
      setAppointmentPages((pages) => ({ ...pages, upcoming: 1, cancelled: 1 }));
      toast.fire({
        icon: "success",
        title: updated.refund_request
          ? "Cancelled · refund request sent for review"
          : "Appointment cancelled",
      });
    } catch (error) {
      showError(error, "Unable to cancel this appointment.");
    }
  };
  const archiveCancelledAppointment = async (appointment) => {
    const result = await Swal.fire({
      icon: "warning",
      title: "Remove cancelled appointment?",
      text: "It will disappear from your booking history. The salon will keep the booking and payment records.",
      showCancelButton: true,
      confirmButtonText: "Remove from my list",
      confirmButtonColor: "#b6424a",
      cancelButtonColor: "#706762",
    });
    if (!result.isConfirmed) return;
    try {
      await api.delete(`/appointments/${appointment.id}/archive/`);
      setAppointments((items) => items.filter((item) => item.id !== appointment.id));
      setAppointmentPages((pages) => ({ ...pages, cancelled: 1 }));
      toast.fire({ icon: "success", title: "Cancelled appointment removed from your list" });
    } catch (error) {
      showError(error, "Unable to remove the cancelled appointment.");
    }
  };
  const upcomingAppointments = appointments.filter(
    (item) => ["pending", "confirmed"].includes(item.booking_status),
  );
  const completedAppointments = appointments.filter(
    (item) => item.booking_status === "completed",
  );
  const cancelledAppointments = appointments.filter((item) => item.booking_status === "cancelled");
  const upcomingPage = paginateAppointments(
    upcomingAppointments,
    appointmentPages.upcoming,
  );
  const completedPage = paginateAppointments(
    completedAppointments,
    appointmentPages.completed,
  );
  const cancelledPage = paginateAppointments(
    cancelledAppointments,
    appointmentPages.cancelled,
  );
  const changeAppointmentPage = (section, page) => {
    setAppointmentPages((currentPages) => ({ ...currentPages, [section]: page }));
  };
  const today = new Date().toISOString().slice(0, 10);
  const upcomingCount = upcomingAppointments.filter(
    (item) => item.appointment_date >= today && ["pending", "confirmed"].includes(item.booking_status),
  ).length;
  const completedCount = completedAppointments.length;

  return (
    <Layout><section className="dashboard-section customer-dashboard">
      <div
        className="customer-dashboard-hero"
        data-reveal="fade-up"
        style={{ backgroundImage: `linear-gradient(90deg, rgba(48, 36, 51, .98) 0%, rgba(82, 50, 76, .9) 48%, rgba(82, 50, 76, .16) 100%), url(${heroCurls})` }}
      >
        <div>
          <p className="eyebrow">Your Luxe account</p>
          <h1>Welcome back, {user.full_name.split(" ")[0]}</h1>
          <p className="dashboard-welcome-copy">Your next little moment of self-care is just around the corner.</p>
        </div>
        <Link className="primary-button dashboard-book-button" to="/hairstyles">Book an appointment <FiArrowUpRight /></Link>
        <span className="dashboard-hero-decoration" aria-hidden="true">L</span>
      </div>

      <div className="customer-dashboard-stats">
        <article className="customer-stat-card upcoming-stat" data-reveal="fade-left">
          <span className="customer-stat-icon"><FiCalendar /></span>
          <div><strong>{upcomingCount}</strong><span>Upcoming visits</span></div>
        </article>
        <article className="customer-stat-card completed-stat" data-reveal="fade-up" style={{ "--reveal-delay": "90ms" }}>
          <span className="customer-stat-icon"><FiScissors /></span>
          <div><strong>{completedCount}</strong><span>Completed visits</span></div>
        </article>
        <article className="customer-stat-card cancelled-stat" data-reveal="fade-right" style={{ "--reveal-delay": "180ms" }}>
          <span className="customer-stat-icon"><FiClock /></span>
          <div><strong>{cancelledAppointments.length}</strong><span>Cancelled visits</span></div>
        </article>
      </div>

      <div className="customer-bookings-grid">
        <section className="customer-bookings-column" data-reveal="fade-left">
          <div className="customer-section-heading"><div><p className="eyebrow">Your schedule</p><h2>My appointments</h2></div><span>{upcomingAppointments.length} total</span></div>
          <div className="appointments">
            {upcomingPage.items.map((item) => <CustomerAppointmentCard key={item.id} item={item} onCancel={cancel} onPayDeposit={payDeposit} onSubmitDepositProof={submitDepositProof} onArchive={archiveCancelledAppointment} onEdit={setEditingAppointment} />)}
            {loading && <p className="booking-empty">Loading your appointments...</p>}
            {!loading && !upcomingAppointments.length && <div className="booking-empty"><FiCalendar /><strong>Your schedule is clear</strong><span>Book a service and it will appear here.</span><Link to="/hairstyles">Explore hairstyles</Link></div>}
            <AppointmentPagination
              label="Appointments"
              page={upcomingPage.page}
              pageCount={upcomingPage.pageCount}
              totalItems={upcomingAppointments.length}
              onPageChange={(page) => changeAppointmentPage("upcoming", page)}
            />
          </div>
        </section>
        <section className="customer-history-overview" data-reveal="fade-up">
          <div className="customer-history-heading">
            <div><p className="eyebrow">Past appointments</p><h2>Booking history</h2></div>
            <p>Review your completed visits and cancelled bookings.</p>
          </div>
          <div className="customer-history-grid">
            <section className="customer-history-section completed-history-section">
              <div className="customer-section-heading"><h3>Completed</h3><span>{completedAppointments.length}</span></div>
              <div className="appointments">
                {completedPage.items.map((item) => <CustomerAppointmentCard key={item.id} item={item} onCancel={cancel} onPayDeposit={payDeposit} onSubmitDepositProof={submitDepositProof} onArchive={archiveCancelledAppointment} onEdit={setEditingAppointment} />)}
                {!loading && !completedAppointments.length && <p className="booking-empty">No completed appointments yet.</p>}
                <AppointmentPagination
                  label="Completed appointments"
                  page={completedPage.page}
                  pageCount={completedPage.pageCount}
                  totalItems={completedAppointments.length}
                  onPageChange={(page) => changeAppointmentPage("completed", page)}
                />
              </div>
            </section>
            <section className="customer-history-section cancelled-history-section">
              <div className="customer-section-heading"><h3>Cancelled</h3><span>{cancelledAppointments.length}</span></div>
              <div className="appointments">
                {cancelledPage.items.map((item) => <CustomerAppointmentCard key={item.id} item={item} onCancel={cancel} onPayDeposit={payDeposit} onSubmitDepositProof={submitDepositProof} onArchive={archiveCancelledAppointment} onEdit={setEditingAppointment} />)}
                {!loading && !cancelledAppointments.length && <p className="booking-empty">No cancelled appointments.</p>}
                <AppointmentPagination
                  label="Cancelled appointments"
                  page={cancelledPage.page}
                  pageCount={cancelledPage.pageCount}
                  totalItems={cancelledAppointments.length}
                  onPageChange={(page) => changeAppointmentPage("cancelled", page)}
                />
              </div>
            </section>
          </div>
        </section>
      </div>
      {editingAppointment && (
        <CustomerAppointmentEditModal
          appointment={editingAppointment}
          onClose={() => setEditingAppointment(null)}
          onSaved={(updated) => {
            setAppointments((items) => items.map((item) => item.id === updated.id ? updated : item));
            setEditingAppointment(null);
            toast.fire({ icon: "success", title: "Appointment updated" });
          }}
        />
      )}
    </section></Layout>
  );
}

function AdminDashboard() {
  const { user, logout } = useAuth();
  const [stats, setStats] = useState(null);
  const [tab, setTab] = useState("overview");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [calendarMonth, setCalendarMonth] = useState(() => new Date());
  const [todayDateKey] = useState(() => {
    const today = new Date();
    return `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;
  });
  const [bookingStatusFilter, setBookingStatusFilter] = useState("all");
  const [categories, setCategories] = useState([]);
  const [hairstyles, setHairstyles] = useState([]);
  const [stylists, setStylists] = useState([]);
  const [editingStylistId, setEditingStylistId] = useState(null);
  const [editingStylist, setEditingStylist] = useState(null);
  const [appointments, setAppointments] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [settings, setSettings] = useState(null);
  const bookingStatusFilters = [
    { status: "all", label: "All" },
    { status: "pending", label: "Pending" },
    { status: "confirmed", label: "Confirmed" },
    { status: "completed", label: "Completed" },
    { status: "cancelled", label: "Cancelled" },
  ];
  const filteredAppointments = bookingStatusFilter === "all"
    ? appointments
    : appointments.filter((appointment) => appointment.booking_status === bookingStatusFilter);
  const navigationItems = [
    { key: "overview", label: "Dashboard", icon: <FiHome /> },
    { key: "bookings", label: "Appointments", icon: <FiCalendar /> },
    { key: "hairstyles", label: "Services", icon: <FiScissors /> },
    { key: "stylists", label: "Stylists", icon: <FiUsers /> },
    { key: "customers", label: "Clients", icon: <FiUsers /> },
    { key: "settings", label: "Salon settings", icon: <FiSettings /> },
  ];

  useEffect(() => {
    if (user?.role !== "admin") return;
    api.get("/admin/dashboard/").then(({ data }) => setStats(data)).catch(() => {});
  }, [user]);

  useEffect(() => {
    if (user?.role !== "admin") return;
    api.get("/categories/").then(({ data }) => setCategories(data.results || data)).catch(() => {});
    api.get("/hairstyles/").then(({ data }) => setHairstyles(data.results || data)).catch(() => {});
    api.get("/stylists/").then(({ data }) => setStylists(data.results || data)).catch(() => {});
    fetchAllResults("/appointments/").then(setAppointments).catch((error) => showError(error, "Unable to load bookings."));
    api.get("/auth/customers/").then(({ data }) => setCustomers(data.results || data)).catch(() => {});
    api.get("/admin/settings/").then(({ data }) => setSettings(data)).catch(() => {});
  }, [user]);

  useEffect(() => {
    if (user?.role !== "admin" || tab !== "bookings") return undefined;
    const intervalId = window.setInterval(() => {
      fetchAllResults("/appointments/")
        .then(setAppointments)
        .catch((error) => showError(error, "Unable to refresh booking payment statuses."));
    }, 5000);
    return () => window.clearInterval(intervalId);
  }, [user, tab]);

  if (!user) return <Navigate to="/login" />;
  if (user.role !== "admin") return <Navigate to="/dashboard" />;

  const refreshHairstyles = () => api.get("/hairstyles/").then(({ data }) => setHairstyles(data.results || data));
  const refreshAppointments = () => fetchAllResults("/appointments/").then(setAppointments);
  const refreshBookingStatuses = async () => {
    try {
      await refreshAppointments();
      toast.fire({ icon: "success", title: "Payment statuses refreshed" });
    } catch (error) {
      showError(error, "Unable to refresh booking payment statuses.");
    }
  };
  const openAppointments = (status = "all") => {
    setTab("bookings");
    setBookingStatusFilter(status);
    setSidebarOpen(false);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const addCategory = async (event) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    try {
      const { data: created } = await api.post("/categories/", {
        category_name: form.get("name"),
        description: form.get("description") || "",
      });
      formElement.reset();
      setCategories((items) => [...items, created].sort((a, b) => a.category_name.localeCompare(b.category_name)));
      toast.fire({ icon: "success", title: "Category added" });
    } catch (error) { showError(error, "Unable to add category."); }
  };

  const addHairstyle = async (event) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    form.set("is_available", formElement.elements.is_available.checked ? "true" : "false");
    try {
      const { data: created } = await api.post("/hairstyles/", form);
      formElement.reset();
      setHairstyles((items) => [...items, created].sort((a, b) => a.hairstyle_name.localeCompare(b.hairstyle_name)));
      toast.fire({ icon: "success", title: "Hairstyle added" });
    } catch (error) { showError(error, "Unable to add hairstyle."); }
  };

  const toggleHairstyleAvailability = async (hairstyle) => {
    const isAvailable = !hairstyle.is_available;
    try {
      const { data: updated } = await api.patch(`/hairstyles/${hairstyle.id}/`, {
        is_available: isAvailable,
      });
      setHairstyles((items) => items.map((item) => item.id === updated.id ? updated : item));
      toast.fire({
        icon: "success",
        title: isAvailable ? "Hairstyle published" : "Hairstyle hidden from customers",
      });
    } catch (error) {
      showError(error, "Unable to update hairstyle availability.");
    }
  };

  const addStylist = async (event) => {
    event.preventDefault();
    const formElement = event.currentTarget;
    const form = new FormData(formElement);
    try {
      const { data: created } = await api.post("/stylists/", {
        full_name: form.get("name"),
        phone_number: form.get("phone"),
        email: form.get("email"),
        is_active: true,
      });
      formElement.reset();
      setStylists((items) => [...items, created].sort((a, b) => a.full_name.localeCompare(b.full_name)));
      toast.fire({ icon: "success", title: "Stylist added" });
    } catch (error) { showError(error, "Unable to add stylist."); }
  };

  const beginStylistEdit = (stylist) => {
    setEditingStylistId(stylist.id);
    setEditingStylist({
      full_name: stylist.full_name,
      phone_number: stylist.phone_number,
      email: stylist.email,
      is_active: stylist.is_active,
    });
  };

  const saveStylist = async (event) => {
    event.preventDefault();
    try {
      const { data: updated } = await api.patch(`/stylists/${editingStylistId}/`, editingStylist);
      setStylists((items) => items.map((item) => item.id === updated.id ? updated : item)
        .sort((a, b) => a.full_name.localeCompare(b.full_name)));
      setEditingStylistId(null);
      setEditingStylist(null);
      toast.fire({ icon: "success", title: "Stylist updated" });
    } catch (error) {
      showError(error, "Unable to update stylist.");
    }
  };

  const deleteStylist = async (stylist) => {
    const result = await Swal.fire({
      icon: "warning",
      title: `Delete ${stylist.full_name}?`,
      text: "A stylist with appointment history cannot be deleted. You can deactivate them instead.",
      showCancelButton: true,
      confirmButtonText: "Delete stylist",
      confirmButtonColor: "#b6424a",
      cancelButtonColor: "#706762",
    });
    if (!result.isConfirmed) return;
    try {
      await api.delete(`/stylists/${stylist.id}/`);
      setStylists((items) => items.filter((item) => item.id !== stylist.id));
      toast.fire({ icon: "success", title: "Stylist deleted" });
    } catch (error) {
      showError(error, "Unable to delete stylist.");
    }
  };

  const updateStatus = async (id, status) => {
    const result = await Swal.fire({
      icon: status === "cancelled" ? "warning" : "question",
      title: `Mark booking ${statusLabel(status).toLowerCase()}?`,
      text: "The customer will see this updated booking status.",
      showCancelButton: true,
      confirmButtonText: `Set ${statusLabel(status)}`,
      confirmButtonColor: status === "cancelled" ? "#b6424a" : "#75445f",
      cancelButtonColor: "#706762",
    });
    if (!result.isConfirmed) {
      await refreshAppointments();
      return;
    }
    try {
      const response = await api.patch(`/appointments/${id}/`, { booking_status: status });
      await refreshAppointments();
      const emailNotification = response.data.email_notification;
      if (status === "confirmed" && emailNotification) {
        toast.fire({
          icon: emailNotification.status === "accepted" ? "info" : "warning",
          title: emailNotification.detail,
        });
        return;
      }
      toast.fire({ icon: "success", title: `Booking ${statusLabel(status).toLowerCase()}` });
    } catch (error) {
      showError(error, "Unable to update booking status.");
      await refreshAppointments();
    }
  };

  const recordBalancePayment = async (appointment) => {
    const balanceDue = Number(appointment.balance_due_amount);
    const result = await Swal.fire({
      icon: "question",
      title: "Confirm balance received?",
      text: `Confirm that KES ${balanceDue.toLocaleString()} has been received in full for this appointment. The customer will see the payment as complete.`,
      showCancelButton: true,
      confirmButtonText: "Yes, balance received",
      confirmButtonColor: "#236a43",
      cancelButtonColor: "#706762",
    });
    if (!result.isConfirmed) return;
    try {
      await api.post(`/appointments/${appointment.id}/record-balance-payment/`);
      await refreshAppointments();
      toast.fire({ icon: "success", title: "Remaining balance recorded" });
    } catch (error) {
      showError(error, "Unable to record the balance payment.");
      await refreshAppointments();
    }
  };

  const viewDepositProof = async (appointment) => {
    let imageUrl;
    try {
      const { data } = await api.get(
        `/appointments/${appointment.id}/deposit-proof-image/`,
        { responseType: "blob" },
      );
      imageUrl = URL.createObjectURL(data);
      await Swal.fire({
        title: `Payment proof · Booking #${appointment.id}`,
        imageUrl,
        imageAlt: "Customer-submitted M-Pesa payment screenshot",
        imageWidth: "100%",
        confirmButtonColor: "#75445f",
      });
    } catch (error) {
      showError(error, "Unable to open the payment screenshot.");
    } finally {
      if (imageUrl) URL.revokeObjectURL(imageUrl);
    }
  };

  const reviewDepositProof = async (appointment, decision) => {
    let note;
    if (decision === "verify") {
      const result = await Swal.fire({
        icon: "warning",
        title: "Verify this deposit?",
        text: "Only continue after checking the transaction code, amount, and time against the M-Pesa transaction record. Customer-submitted codes and screenshots are not independently authenticated.",
        showCancelButton: true,
        confirmButtonText: "I checked the transaction",
        confirmButtonColor: "#75445f",
        cancelButtonColor: "#706762",
      });
      if (!result.isConfirmed) return;
    } else {
      const result = await Swal.fire({
        icon: "question",
        title: "Reject this payment proof?",
        input: "textarea",
        inputLabel: "Tell the customer what needs correcting",
        inputPlaceholder: "For example, the transaction code or amount could not be verified.",
        inputValidator: (value) => value?.trim() ? undefined : "Enter a reason for rejection.",
        showCancelButton: true,
        confirmButtonText: "Reject proof",
        confirmButtonColor: "#b6424a",
        cancelButtonColor: "#706762",
      });
      if (!result.isConfirmed) return;
      note = result.value.trim();
    }
    try {
      await api.post(
        `/appointments/${appointment.id}/${decision}-deposit-proof/`,
        decision === "reject" ? { note } : {},
      );
      await refreshAppointments();
      toast.fire({
        icon: "success",
        title: decision === "verify" ? "Deposit verified" : "Payment proof rejected",
      });
    } catch (error) {
      showError(error, `Unable to ${decision} payment proof.`);
      await refreshAppointments();
    }
  };

  const reviewRefund = async (appointment, action) => {
    let payload = { action };
    if (action === "record_refund") {
      const result = await Swal.fire({
        icon: "warning",
        title: "Record the refund transfer",
        text: "Send the refund through M-Pesa outside this system first. This action only records the completed transfer.",
        html: `
          <label class="refund-swal-field" for="refund-amount">Amount refunded (KES)</label>
          <input id="refund-amount" class="swal2-input" type="number" min="1" max="${appointment.refund_request.amount_requested}" value="${appointment.refund_request.amount_requested}">
          <label class="refund-swal-field" for="refund-reference">M-Pesa refund reference</label>
          <input id="refund-reference" class="swal2-input" type="text" maxlength="40" autocomplete="off">
        `,
        showCancelButton: true,
        confirmButtonText: "Record completed refund",
        confirmButtonColor: "#236a43",
        cancelButtonColor: "#706762",
        preConfirm: () => {
          const amount = Number(document.getElementById("refund-amount")?.value);
          const reference = document.getElementById("refund-reference")?.value.trim();
          if (!Number.isInteger(amount) || amount < 1 || amount > appointment.refund_request.amount_requested) {
            Swal.showValidationMessage(`Enter an amount from KES 1 to ${Number(appointment.refund_request.amount_requested).toLocaleString()}.`);
            return undefined;
          }
          if (!/^[A-Za-z0-9]{5,40}$/.test(reference || "")) {
            Swal.showValidationMessage("Enter a valid M-Pesa reference using 5–40 letters or numbers.");
            return undefined;
          }
          return { amount_refunded: amount, refund_reference: reference };
        },
      });
      if (!result.isConfirmed) return;
      payload = { ...payload, ...result.value };
    } else {
      const isApproval = action === "approve";
      const result = await Swal.fire({
        icon: isApproval ? "question" : "warning",
        title: isApproval ? "Approve refund request?" : "Decline refund request?",
        text: isApproval
          ? "Approval does not transfer money. Send the refund manually through M-Pesa, then record its reference."
          : "The customer will see that no refund was approved.",
        input: "textarea",
        inputLabel: isApproval ? "Optional note for the customer" : "Reason for declining",
        inputPlaceholder: isApproval ? "Add any useful details." : "Explain why the refund was declined.",
        inputValidator: (value) => !isApproval && !value?.trim()
          ? "Enter a reason for declining this request."
          : undefined,
        showCancelButton: true,
        confirmButtonText: isApproval ? "Approve for manual refund" : "Decline request",
        confirmButtonColor: isApproval ? "#236a43" : "#b6424a",
        cancelButtonColor: "#706762",
      });
      if (!result.isConfirmed) return;
      payload = { ...payload, admin_note: result.value.trim() };
    }

    try {
      await api.post(`/appointments/${appointment.id}/review-refund/`, payload);
      await refreshAppointments();
      toast.fire({
        icon: "success",
        title: action === "approve"
          ? "Refund approved for manual processing"
          : action === "decline"
            ? "Refund request declined"
            : "Refund transfer recorded",
      });
    } catch (error) {
      showError(error, "Unable to update the refund request.");
      await refreshAppointments();
    }
  };

  const resendConfirmationEmail = async (appointment) => {
    const result = await Swal.fire({
      icon: "question",
      title: "Resend confirmation email?",
      text: "The customer may receive another copy of this email.",
      showCancelButton: true,
      confirmButtonText: "Resend email",
      confirmButtonColor: "#75445f",
      cancelButtonColor: "#706762",
    });
    if (!result.isConfirmed) return;

    try {
      const response = await api.post(`/appointments/${appointment.id}/resend-confirmation-email/`);
      const emailNotification = response.data.email_notification;
      toast.fire({
        icon: emailNotification.status === "accepted" ? "info" : "warning",
        title: emailNotification.detail,
      });
    } catch (error) {
      showError(error, "Unable to resend confirmation email.");
    }
  };

  const deleteHairstyle = async (id) => {
    const result = await Swal.fire({
      icon: "warning",
      title: "Delete this hairstyle?",
      text: "Hairstyles with appointment history are kept for booking records. You can hide them from new bookings instead.",
      showCancelButton: true,
      confirmButtonText: "Delete hairstyle",
      confirmButtonColor: "#b6424a",
      cancelButtonColor: "#706762",
    });
    if (!result.isConfirmed) return;
    try {
      await api.delete(`/hairstyles/${id}/`);
      await refreshHairstyles();
      toast.fire({ icon: "success", title: "Hairstyle deleted" });
    } catch (error) {
      showError(error, "Unable to delete hairstyle.");
    }
  };

  const toggleCustomer = async (customer) => {
    try {
      await api.patch(`/auth/customers/${customer.id}/`, { is_active: !customer.is_active });
      const response = await api.get("/auth/customers/");
      setCustomers(response.data.results || response.data);
      toast.fire({ icon: "success", title: `Customer ${customer.is_active ? "deactivated" : "activated"}` });
    } catch (error) {
      showError(error, "Unable to update customer.");
    }
  };

  const saveSettings = async (event) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const payload = {
      opening_time: form.get("opening_time"),
      closing_time: form.get("closing_time"),
      working_days: settings.working_days,
      booking_advance_days: Number(form.get("booking_advance_days")),
      cancellation_policy: form.get("cancellation_policy"),
      break_start: form.get("break_start") || null,
      break_end: form.get("break_end") || null,
      salon_name: form.get("salon_name"),
      salon_phone: form.get("salon_phone"),
      salon_email: form.get("salon_email"),
    };
    try {
      await api.put("/admin/settings/", payload);
      toast.fire({ icon: "success", title: "Salon settings saved" });
    } catch (error) {
      showError(error, "Unable to save salon settings.");
    }
  };

  const calendarYear = calendarMonth.getFullYear();
  const calendarMonthIndex = calendarMonth.getMonth();
  const calendarStartDay = new Date(calendarYear, calendarMonthIndex, 1).getDay();
  const calendarDaysInMonth = new Date(calendarYear, calendarMonthIndex + 1, 0).getDate();
  const bookedDates = new Set(appointments
    .filter((appointment) => ["pending", "confirmed"].includes(appointment.booking_status))
    .map((appointment) => appointment.appointment_date));
  const calendarDays = Array.from({ length: 42 }, (_, index) => {
    const day = index - calendarStartDay + 1;
    if (day < 1 || day > calendarDaysInMonth) return null;
    return {
      day,
      dateKey: `${calendarYear}-${String(calendarMonthIndex + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`,
    };
  });
  const upcomingAppointments = appointments
    .filter((appointment) => appointment.appointment_date >= todayDateKey
      && ["pending", "confirmed"].includes(appointment.booking_status))
    .sort((first, second) => first.appointment_date.localeCompare(second.appointment_date)
      || first.start_time.localeCompare(second.start_time))
    .slice(0, 4);
  const recentAppointments = [...appointments]
    .sort((first, second) => String(second.created_at || second.appointment_date)
      .localeCompare(String(first.created_at || first.appointment_date)))
    .slice(0, 4);
  const adminFirstName = user.full_name?.trim().split(/\s+/)[0] || "Admin";
  const adminInitials = user.full_name?.trim().split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase() || "A";
  const activeTabLabel = navigationItems.find((item) => item.key === tab)?.label || "Dashboard";

  return (
    <section className={`admin-page${sidebarOpen ? " sidebar-open" : ""}`}>
      <aside className="admin-sidebar">
        <Link className="admin-brand" to="/admin" onClick={() => { setTab("overview"); setSidebarOpen(false); }}>
          <span className="admin-brand-mark">L</span>
          <span><strong>{settings?.salon_name || "Luxe Hair Studio"}</strong><small>ADMIN WORKSPACE</small></span>
        </Link>
        <p className="admin-nav-label">Workspace</p>
        <nav className="admin-sidebar-nav" aria-label="Admin navigation">
          {navigationItems.map(({ key, label, icon }) => (
            <button
              type="button"
              key={key}
              className={tab === key ? "active" : ""}
              aria-current={tab === key ? "page" : undefined}
              onClick={() => { setTab(key); setSidebarOpen(false); }}
            >
              {icon}<span>{label}</span>
              {key === "bookings" && Number(stats?.pending) > 0 && <span className="admin-nav-count">{stats.pending}</span>}
            </button>
          ))}
        </nav>
        <div className="admin-sidebar-note">
          <span className="admin-sidebar-note-mark"><FiScissors /></span>
          <strong>Beauty in every detail</strong>
          <small>Your salon, beautifully managed.</small>
        </div>
        <button type="button" className="admin-logout-button" onClick={logout}><FiLogOut /><span>Sign out</span></button>
      </aside>
      {sidebarOpen && <button type="button" className="admin-sidebar-backdrop" aria-label="Close navigation" onClick={() => setSidebarOpen(false)} />}
      <div className="admin-workspace">
        <header className="admin-topbar">
          <div className="admin-topbar-heading">
            <button type="button" className="admin-menu-toggle" aria-label="Toggle admin navigation" onClick={() => setSidebarOpen((open) => !open)}>
              {sidebarOpen ? <FiX /> : <FiMenu />}
            </button>
            <div><span>Workspace</span><strong>{activeTabLabel}</strong></div>
          </div>
          <div className="admin-topbar-actions">
            <button type="button" className="admin-notification-button" onClick={() => openAppointments("pending")} aria-label={`${stats?.pending || 0} pending appointments`}>
              <FiBell />
              {Number(stats?.pending) > 0 && <span>{stats.pending}</span>}
            </button>
            <div className="admin-profile">
              <span className="admin-profile-avatar">{adminInitials}</span>
              <span><strong>{user.full_name}</strong><small>Administrator</small></span>
            </div>
          </div>
        </header>
        <main className="admin-content">
          {tab === "overview" && stats && (
            <div className="admin-overview">
              <div className="admin-overview-heading">
                <div><p className="eyebrow">SALON OVERVIEW</p><h1>Welcome back, {adminFirstName}</h1><p>Here’s what’s happening at your salon today.</p></div>
                <button type="button" className="admin-outline-button" onClick={() => openAppointments("all")}>View appointments <FiArrowUpRight /></button>
              </div>
              <section className="admin-welcome-banner" style={{ backgroundImage: `linear-gradient(90deg, rgba(47, 31, 44, .9) 0%, rgba(47, 31, 44, .74) 48%, rgba(47, 31, 44, .08) 100%), url(${heroStyling})` }}>
                <div>
                  <span className="admin-banner-eyebrow">A BEAUTIFUL DAY TO CREATE</span>
                  <h2>Make today<br />a little more beautiful.</h2>
                  <p>Keep your team, appointments, and salon services in perfect harmony.</p>
                  <button type="button" className="admin-banner-button" onClick={() => openAppointments("all")}>Manage schedule <FiArrowUpRight /></button>
                </div>
                <span className="admin-banner-caption">{settings?.salon_name || "Luxe Hair Studio"}</span>
              </section>
              <div className="admin-metric-grid">
                {[
                  { label: "Today's appointments", value: stats.daily_bookings, note: "Scheduled for today", icon: <FiCalendar />, tone: "rose" },
                  { label: "Total clients", value: stats.total_customers, note: "Registered customers", icon: <FiUsers />, tone: "gold" },
                  { label: "Recorded revenue", value: `KES ${Number(stats.revenue || 0).toLocaleString()}`, note: "Payments recorded", icon: <FiCreditCard />, tone: "plum" },
                  { label: "Confirmed bookings", value: stats.confirmed, note: "Ready for their visit", icon: <FiCheckCircle />, tone: "green" },
                ].map(({ label, value, note, icon, tone }) => (
                  <article className={`admin-metric-card metric-${tone}`} key={label}>
                    <span className="admin-metric-icon">{icon}</span>
                    <p>{label}</p><strong>{value ?? 0}</strong><small>{note}</small>
                  </article>
                ))}
              </div>
              <div className="admin-overview-grid">
                <section className="admin-panel admin-upcoming-panel">
                  <div className="admin-panel-heading">
                    <div><span className="admin-section-kicker">YOUR SCHEDULE</span><h2>Upcoming appointments</h2></div>
                    <button type="button" className="admin-panel-link" onClick={() => openAppointments("all")}>View all <FiArrowUpRight /></button>
                  </div>
                  {upcomingAppointments.length ? (
                    <div className="admin-upcoming-list">
                      {upcomingAppointments.map((item) => (
                        <article className="admin-upcoming-row" key={item.id}>
                          <span className="admin-upcoming-date"><strong>{item.appointment_date.slice(8, 10)}</strong><small>{new Date(`${item.appointment_date}T00:00:00`).toLocaleDateString("en-KE", { month: "short" })}</small></span>
                          <span className="admin-upcoming-client"><strong>{item.customer_name}</strong><small>{item.hairstyle_name}{item.stylist_name ? ` · ${item.stylist_name}` : ""}</small></span>
                          <span className="admin-upcoming-time"><FiClock /> {item.start_time.slice(0, 5)}</span>
                          <span className={`admin-status-pill ${statusClass(item.booking_status)}`}>{statusLabel(item.booking_status)}</span>
                        </article>
                      ))}
                    </div>
                  ) : <p className="admin-empty-note">No upcoming appointments are scheduled.</p>}
                </section>
                <section className="admin-panel admin-calendar-panel">
                  <div className="admin-panel-heading">
                    <div><span className="admin-section-kicker">AT A GLANCE</span><h2>Appointment calendar</h2></div>
                    <div className="admin-calendar-controls">
                      <button type="button" aria-label="Previous month" onClick={() => setCalendarMonth((current) => new Date(current.getFullYear(), current.getMonth() - 1, 1))}><FiChevronLeft /></button>
                      <button type="button" aria-label="Next month" onClick={() => setCalendarMonth((current) => new Date(current.getFullYear(), current.getMonth() + 1, 1))}><FiChevronRight /></button>
                    </div>
                  </div>
                  <strong className="admin-calendar-month">{calendarMonth.toLocaleDateString("en-KE", { month: "long", year: "numeric" })}</strong>
                  <div className="admin-calendar-grid" role="grid" aria-label="Appointment calendar">
                    {["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"].map((day) => <span className="admin-calendar-weekday" key={day}>{day}</span>)}
                    {calendarDays.map((date, index) => date ? (
                      <span className={`admin-calendar-day${date.dateKey === todayDateKey ? " today" : ""}${bookedDates.has(date.dateKey) ? " has-booking" : ""}`} key={date.dateKey} role="gridcell" aria-label={`${date.dateKey}${bookedDates.has(date.dateKey) ? ", appointment scheduled" : ""}`}>
                        {date.day}{bookedDates.has(date.dateKey) && <i />}
                      </span>
                    ) : <span className="admin-calendar-day empty" key={`empty-${calendarYear}-${calendarMonthIndex}-${index}`} />)}
                  </div>
                  <div className="admin-calendar-legend"><span /><small>Appointment scheduled</small></div>
                </section>
              </div>
              <div className="admin-overview-grid admin-bottom-grid">
                <section className="admin-panel admin-recent-panel">
                  <div className="admin-panel-heading">
                    <div><span className="admin-section-kicker">LATEST ACTIVITY</span><h2>Recent bookings</h2></div>
                    <button type="button" className="admin-panel-link" onClick={() => openAppointments("all")}>View all <FiArrowUpRight /></button>
                  </div>
                  {recentAppointments.length ? (
                    <div className="admin-recent-list">
                      {recentAppointments.map((item) => (
                        <article className="admin-recent-row" key={item.id}>
                          <span className="admin-recent-avatar">{item.customer_name?.[0]?.toUpperCase() || "C"}</span>
                          <span className="admin-recent-details"><strong>{item.customer_name}</strong><small>{item.hairstyle_name} · {formatAppointmentDate(item.appointment_date)}</small></span>
                          <span className={`admin-status-pill ${statusClass(item.booking_status)}`}>{statusLabel(item.booking_status)}</span>
                        </article>
                      ))}
                    </div>
                  ) : <p className="admin-empty-note">New bookings will appear here.</p>}
                </section>
                <section className="admin-panel admin-quick-actions">
                  <div className="admin-panel-heading"><div><span className="admin-section-kicker">SHORTCUTS</span><h2>Quick actions</h2></div></div>
                  <button type="button" onClick={() => openAppointments("all")}><span className="quick-action-icon"><FiCalendar /></span><span><strong>Manage appointments</strong><small>Review bookings and update statuses</small></span><FiArrowUpRight /></button>
                  <button type="button" onClick={() => openAppointments("pending")}><span className="quick-action-icon"><FiCreditCard /></span><span><strong>Review pending bookings</strong><small>Check booking status and deposits</small></span><FiArrowUpRight /></button>
                  <button type="button" onClick={() => { setTab("hairstyles"); window.scrollTo({ top: 0, behavior: "smooth" }); }}><span className="quick-action-icon"><FiScissors /></span><span><strong>Add a salon service</strong><small>Update styles and prices</small></span><FiArrowUpRight /></button>
                </section>
              </div>
            </div>
          )}
          {tab === "hairstyles" && (
            <>
              <div className="admin-heading"><div><p className="eyebrow">Catalog</p><h1>Hairstyles & prices</h1></div></div>
              <form className="admin-form" onSubmit={addCategory}><h3>Add category</h3><input name="name" placeholder="Category name" required /><input name="description" placeholder="Description" /><button className="primary-button">Add category</button></form>
              <form className="admin-form" onSubmit={addHairstyle}><h3>Add hairstyle</h3>
                <input name="hairstyle_name" placeholder="Hairstyle name" required />
                <select name="category" required><option value="">Category</option>{categories.map((item) => <option key={item.id} value={item.id}>{item.category_name}</option>)}</select>
                <input name="description" placeholder="Description" required />
                <input name="price" type="number" min="0" step="0.01" placeholder="Price in KES" required />
                <input name="duration_minutes" type="number" min="15" placeholder="Duration in minutes" required />
                <input name="image" type="file" accept="image/*" />
                <label className="availability-field"><input name="is_available" type="checkbox" defaultChecked /> Available for customer bookings</label>
                <button className="primary-button">Add hairstyle</button>
              </form>
              <div className="admin-table">{hairstyles.map((item) => (
                <article key={item.id}>
                  <div>{item.image ? <img src={item.image} alt="" /> : <span className="table-mark">{item.hairstyle_name[0]}</span>}<span><strong>{item.hairstyle_name}</strong><small>{item.category_name}</small></span></div>
                  <strong>KES {Number(item.price).toLocaleString()}</strong>
                  <span>{item.duration_minutes} min<small className={item.is_available ? "stylist-active" : "stylist-inactive"}>{item.is_available ? "Published" : "Hidden"}</small></span>
                  <div className="row-actions">
                    <button className="edit-button" aria-label={`${item.is_available ? "Hide" : "Publish"} ${item.hairstyle_name}`} onClick={() => toggleHairstyleAvailability(item)}>{item.is_available ? "Hide" : "Publish"}</button>
                    <button className="danger-button" onClick={() => deleteHairstyle(item.id)}>Delete</button>
                  </div>
                </article>
              ))}</div>
            </>
          )}
          {tab === "stylists" && (
            <>
              <p className="eyebrow">Team</p><h1>Stylists</h1>
              <form className="admin-form" onSubmit={addStylist}><h3>Add stylist</h3><input name="name" placeholder="Full name" required /><input name="phone" placeholder="Phone number" /><input name="email" type="email" placeholder="Email" /><button className="primary-button">Add stylist</button></form>
              <div className="admin-table">{stylists.map((item) => (
                <div className="stylist-record" key={item.id}>
                  <article>
                    <div><span className="table-mark">{item.full_name[0]}</span><span><strong>{item.full_name}</strong><small>{item.email}</small></span></div>
                    <span>{item.phone_number || "—"}</span>
                    <span className={item.is_active ? "stylist-active" : "stylist-inactive"}>{item.is_active ? "Active" : "Inactive"}</span>
                    <div className="row-actions">
                      <button className="edit-button" onClick={() => beginStylistEdit(item)}>Edit</button>
                      <button className="danger-button" onClick={() => deleteStylist(item)}>Delete</button>
                    </div>
                  </article>
                  {editingStylistId === item.id && editingStylist && (
                    <form className="stylist-edit-form" onSubmit={saveStylist}>
                      <label>Name<input value={editingStylist.full_name} onChange={(event) => setEditingStylist({ ...editingStylist, full_name: event.target.value })} required /></label>
                      <label>Phone<input value={editingStylist.phone_number} onChange={(event) => setEditingStylist({ ...editingStylist, phone_number: event.target.value })} /></label>
                      <label>Email<input type="email" value={editingStylist.email} onChange={(event) => setEditingStylist({ ...editingStylist, email: event.target.value })} /></label>
                      <label>Status<select value={editingStylist.is_active ? "active" : "inactive"} onChange={(event) => setEditingStylist({ ...editingStylist, is_active: event.target.value === "active" })}><option value="active">Active</option><option value="inactive">Inactive</option></select></label>
                      <div className="row-actions"><button className="primary-button">Save changes</button><button type="button" className="edit-button" onClick={() => { setEditingStylistId(null); setEditingStylist(null); }}>Cancel</button></div>
                    </form>
                  )}
                </div>
              ))}</div>
            </>
          )}
          {tab === "bookings" && (
            <>
              <div className="admin-bookings-heading">
                <div><p className="eyebrow">Management</p><h1>Appointments</h1></div>
                <button type="button" className="edit-button" onClick={refreshBookingStatuses}>Refresh payments</button>
              </div>
              <div className="booking-status-filters" aria-label="Filter appointments by status">
                {bookingStatusFilters.map(({ status, label }) => {
                  const count = status === "all"
                    ? appointments.length
                    : appointments.filter((appointment) => appointment.booking_status === status).length;
                  return (
                    <button
                      key={status}
                      type="button"
                      className={`booking-status-filter${bookingStatusFilter === status ? " active" : ""}`}
                      aria-pressed={bookingStatusFilter === status}
                      onClick={() => setBookingStatusFilter(status)}
                    >
                      {label}<span>{count}</span>
                    </button>
                  );
                })}
              </div>
              <div className="admin-table booking-table">
                {filteredAppointments.map((item) => (
                  <article key={item.id}>
                    <div className="booking-customer">
                      <span className="booking-avatar" aria-hidden="true">{item.customer_name?.[0]?.toUpperCase() || "C"}</span>
                      <span className="booking-customer-details">
                        <small>Customer</small>
                        <strong>{item.customer_name}</strong>
                      </span>
                    </div>
                    <div className="booking-service">
                      <small>Service</small>
                      <strong>{item.hairstyle_name}</strong>
                      <span>KES {Number(item.total_price).toLocaleString()}</span>
                    </div>
                    <div className="booking-stylist">
                      <small>Selected stylist</small>
                      <strong>{item.stylist_name || "Not assigned"}</strong>
                    </div>
                    <div className="booking-schedule">
                      <small>Appointment</small>
                      <span><FiCalendar /> {formatAppointmentDate(item.appointment_date)}</span>
                      <span><FiClock /> {item.start_time.slice(0, 5)}</span>
                    </div>
                    <div className="booking-status-control">
                      <small className="booking-field-label">Booking status</small>
                      <span className={statusClass(item.booking_status)}>{statusLabel(item.booking_status)}</span>
                      {item.cancellation_reason && <small className="cancellation-reason">Reason: {cancellationReasonLabel(item.cancellation_reason)}</small>}
                      <select aria-label={`Update booking status for ${item.customer_name}`} className={`status-select status-${item.booking_status}`} value={item.booking_status} disabled={item.booking_status === "cancelled" && Boolean(item.cancellation_reason)} onChange={(event) => updateStatus(item.id, event.target.value)}>
                        <option value="pending">Pending</option><option value="confirmed" disabled={item.deposit_status !== "paid"}>Confirmed</option><option value="completed" disabled={item.deposit_status !== "paid" || Number(item.balance_due_amount) > 0}>Completed</option><option value="cancelled">Cancelled</option>
                      </select>
                      {item.booking_status === "confirmed" && item.deposit_status === "paid" && Number(item.balance_due_amount) > 0 && (
                        <small className="balance-completion-hint">Record the remaining balance before completing.</small>
                      )}
                      {item.booking_status === "confirmed" && <button type="button" className="edit-button" onClick={() => resendConfirmationEmail(item)}>Resend email</button>}
                      {item.booking_status === "cancelled" && item.cancellation_reason && <small className="cancellation-reason">Cancelled by customer — status locked</small>}
                    </div>
                    <section className={`booking-payment-panel deposit-panel-${item.deposit_status}`}>
                      <div className="booking-payment-heading">
                        <div>
                          <small>Deposit payment</small>
                          <strong>{depositStatusLabel(item.deposit_status)}</strong>
                        </div>
                        {item.deposit_proof?.status === "pending" && item.deposit_status !== "paid" && (
                          <span className="proof-review-needed">Proof needs review</span>
                        )}
                      </div>
                      <div className="booking-payment-metrics">
                        {item.deposit_status === "paid" ? (
                          <>
                            <div>
                              <small>Amount received</small>
                              <strong>KES {Number(item.deposit_paid_amount || 0).toLocaleString()}</strong>
                            </div>
                            <div>
                              <small>Balance remaining</small>
                              <strong>KES {Number(item.balance_due_amount).toLocaleString()}</strong>
                            </div>
                            <div>
                              <small>{item.deposit_paid_at_label || "Payment received at"}</small>
                              <strong>{formatPaymentDateTime(item.deposit_paid_at)}</strong>
                            </div>
                          </>
                        ) : (
                          <>
                            <div>
                              <small>Selected deposit</small>
                              <strong>KES {Number(item.deposit_amount).toLocaleString()}</strong>
                            </div>
                            <div>
                              <small>Balance after deposit</small>
                              <strong>KES {Number(item.balance_due_amount).toLocaleString()}</strong>
                            </div>
                          </>
                        )}
                        {item.deposit_phone_number && (
                          <div>
                            <small>M-Pesa phone</small>
                            <strong>{item.deposit_phone_number}</strong>
                          </div>
                        )}
                        {item.deposit_receipt_number && (
                          <div>
                            <small>M-Pesa receipt</small>
                            <strong>{item.deposit_receipt_number}</strong>
                          </div>
                        )}
                      </div>
                      {item.balance_paid_at && (
                        <div className="balance-payment-record">
                          <div>
                            <strong>Balance received</strong>
                            <span>KES {Number(item.balance_paid_amount || 0).toLocaleString()} · {formatPaymentDateTime(item.balance_paid_at)}</span>
                            {item.balance_paid_by_name && <small>Recorded by {item.balance_paid_by_name}</small>}
                          </div>
                        </div>
                      )}
                      {item.booking_status === "confirmed" && item.deposit_status === "paid" && Number(item.balance_due_amount) > 0 && (
                        <div className="balance-payment-action">
                          <div>
                            <strong>Remaining balance</strong>
                            <span>KES {Number(item.balance_due_amount).toLocaleString()}</span>
                          </div>
                          <button type="button" className="balance-payment-button" onClick={() => recordBalancePayment(item)}>
                            Confirm balance received
                          </button>
                        </div>
                      )}
                      {item.is_fully_paid && !item.balance_paid_at && (
                        <p className="full-payment-confirmed">Paid in full — no balance remains.</p>
                      )}
                      {["failed", "review", "expired"].includes(item.deposit_status) && item.deposit_status_detail && (
                        <p className="booking-payment-alert">{item.deposit_status_detail}</p>
                      )}
                      {item.deposit_proof && (
                        <div className={`admin-deposit-proof proof-${item.deposit_proof.status}`}>
                          <div className="admin-deposit-proof-heading">
                            <div>
                              <small>Customer-submitted proof</small>
                              <strong>{proofStatusLabel(item.deposit_proof.status)}</strong>
                            </div>
                            {item.deposit_proof.has_screenshot && (
                              <button type="button" className="edit-button" onClick={() => viewDepositProof(item)}>View screenshot</button>
                            )}
                          </div>
                          <div className="deposit-proof-details">
                            {item.deposit_proof.transaction_code && (
                              <div>
                                <small>Transaction code</small>
                                <strong>{item.deposit_proof.transaction_code}</strong>
                              </div>
                            )}
                            <div>
                              <small>Amount reported by customer</small>
                              <strong>KES {Number(item.deposit_proof.amount_paid).toLocaleString()}</strong>
                            </div>
                            <div>
                              <small>Submitted</small>
                              <strong>{formatPaymentDateTime(item.deposit_proof.submitted_at)}</strong>
                            </div>
                            {item.deposit_proof.reviewed_by && (
                              <div>
                                <small>Reviewed by</small>
                                <strong>{item.deposit_proof.reviewed_by}</strong>
                              </div>
                            )}
                          </div>
                          {item.deposit_proof.review_note && (
                            <p className="deposit-proof-review-note">
                              <strong>Admin note</strong>
                              <span>{item.deposit_proof.review_note}</span>
                            </p>
                          )}
                          {item.deposit_proof.status === "pending" && item.booking_status !== "cancelled" && item.deposit_status !== "paid" && (
                            <div className="deposit-proof-review-actions">
                              <button type="button" className="primary-button" onClick={() => reviewDepositProof(item, "verify")}>Verify deposit</button>
                              <button type="button" className="danger-button" onClick={() => reviewDepositProof(item, "reject")}>Reject proof</button>
                            </div>
                          )}
                          {item.deposit_proof.status === "pending" && item.booking_status === "cancelled" && (
                            <small className="refund-proof-review-hint">Review this payment evidence as part of the refund request.</small>
                          )}
                        </div>
                      )}
                    </section>
                    {item.refund_request && (
                      <section className={`admin-refund-request refund-${item.refund_request.status}`}>
                        <div className="admin-refund-heading">
                          <div>
                            <small>Deposit refund request</small>
                            <strong>{refundStatusLabel(item.refund_request.status)}</strong>
                          </div>
                          <span>KES {Number(item.refund_request.amount_requested).toLocaleString()} requested</span>
                        </div>
                        {item.refund_request.status === "pending" && (
                          <>
                            <p>Check the M-Pesa record or customer payment evidence and salon policy. Approval does not transfer money.</p>
                            <div className="admin-refund-actions">
                              <button type="button" className="primary-button" onClick={() => reviewRefund(item, "approve")}>Approve refund</button>
                              <button type="button" className="danger-button" onClick={() => reviewRefund(item, "decline")}>Decline request</button>
                            </div>
                          </>
                        )}
                        {item.refund_request.status === "approved" && (
                          <>
                            <p>Refund approved. Send the payment manually through M-Pesa before recording it here.</p>
                            <button type="button" className="primary-button" onClick={() => reviewRefund(item, "record_refund")}>Record completed refund</button>
                          </>
                        )}
                        {item.refund_request.status === "declined" && (
                          <p>No refund was recorded. {item.refund_request.admin_note}</p>
                        )}
                        {item.refund_request.status === "refunded" && (
                          <div className="admin-refund-record">
                            <strong>KES {Number(item.refund_request.amount_refunded).toLocaleString()} refunded</strong>
                            <span>M-Pesa reference: {item.refund_request.refund_reference}</span>
                            <small>Recorded by {item.refund_request.processed_by_name || "admin"} · {formatPaymentDateTime(item.refund_request.processed_at)}</small>
                          </div>
                        )}
                        {item.refund_request.status === "approved" && item.refund_request.admin_note && (
                          <small className="admin-refund-note">Admin note: {item.refund_request.admin_note}</small>
                        )}
                      </section>
                    )}
                  </article>
                ))}
                {!filteredAppointments.length && (
                  <p className="booking-filter-empty">
                    No {bookingStatusFilter === "all" ? "" : `${bookingStatusFilter} `}appointments found.
                  </p>
                )}
              </div>
            </>
          )}
          {tab === "customers" && (
            <>
              <p className="eyebrow">Accounts</p><h1>Customers</h1>
              <div className="admin-table">{customers.map((item) => <article key={item.id}><div><span className="table-mark">{item.full_name?.[0] || "C"}</span><span><strong>{item.full_name}</strong><small>{item.email}</small></span></div><span>{item.phone_number}</span><button className={item.is_active ? "danger-button" : "primary-button"} onClick={() => toggleCustomer(item)}>{item.is_active ? "Deactivate" : "Activate"}</button></article>)}</div>
            </>
          )}
          {tab === "settings" && settings && (
            <>
              <p className="eyebrow">Operations</p><h1>Salon settings</h1>
              <form className="settings-form" onSubmit={saveSettings}>
                <label>Salon name<input name="salon_name" defaultValue={settings.salon_name} /></label>
                <label>Contact phone<input name="salon_phone" defaultValue={settings.salon_phone} /></label>
                <label>Contact email<input name="salon_email" type="email" defaultValue={settings.salon_email} /></label>
                <label>Opening time<input name="opening_time" type="time" defaultValue={settings.opening_time} /></label>
                <label>Closing time<input name="closing_time" type="time" defaultValue={settings.closing_time} /></label>
                <label>Break start<input name="break_start" type="time" defaultValue={settings.break_start || ""} /></label>
                <label>Break end<input name="break_end" type="time" defaultValue={settings.break_end || ""} /></label>
                <label>Maximum advance days<input name="booking_advance_days" type="number" min="1" defaultValue={settings.booking_advance_days} /></label>
                <label className="wide">Cancellation policy<textarea name="cancellation_policy" defaultValue={settings.cancellation_policy} /></label>
                <button className="primary-button wide">Save settings</button>
              </form>
            </>
          )}
        </main>
      </div>
    </section>
  );
}

function Protected({ children, admin }) {
  const { user, loading } = useAuth();
  if (loading) return null;
  if (!user) return <Navigate to="/login" />;
  if (admin && user.role !== "admin") return <Navigate to="/dashboard" />;
  return children;
}

function GoogleAuthBoundary() {
  const googleClientId = import.meta.env.VITE_GOOGLE_CLIENT_ID?.trim() || "";
  const authRoutes = <Outlet />;
  return googleClientId
    ? <GoogleOAuthProvider clientId={googleClientId}>{authRoutes}</GoogleOAuthProvider>
    : authRoutes;
}

function PublicOnly({ children }) {
  const { user, loading } = useAuth();
  if (loading) return null;
  if (user?.role === "admin") return <Navigate to="/admin" />;
  return children;
}

export default function App() {
  return (
    <AuthProvider><BrowserRouter><Routes>
      <Route path="/" element={<PublicOnly><Home /></PublicOnly>} />
      <Route path="/hairstyles" element={<PublicOnly><Hairstyles /></PublicOnly>} />
      <Route path="/book-appointment" element={<PublicOnly><Hairstyles bookingFlow /></PublicOnly>} />
      <Route path="/hairstyles/:id" element={<PublicOnly><Booking /></PublicOnly>} />
      <Route element={<GoogleAuthBoundary />}>
        <Route path="/login" element={<PublicOnly><AuthPage registerPage={false} /></PublicOnly>} />
        <Route path="/register" element={<PublicOnly><AuthPage registerPage={true} /></PublicOnly>} />
      </Route>
      <Route path="/forgot-password" element={<PasswordResetPage confirm={false} />} />
      <Route path="/reset-password/:uid/:token" element={<PasswordResetPage confirm />} />
      <Route path="/dashboard" element={<Protected><Dashboard /></Protected>} />
      <Route path="/admin" element={<Protected admin><AdminDashboard /></Protected>} />
    </Routes></BrowserRouter></AuthProvider>
  );
}
