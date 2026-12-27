'use client';

import { Bot, Shield, FileText, Heart, ArrowRight, Activity, Users, Lock, ChevronRight, Zap } from 'lucide-react';
import Link from 'next/link';

export default function LandingPage() {
  return (
    <div className="landing-root" style={{ backgroundColor: 'var(--cream-50)', minHeight: '100vh', color: 'var(--coffee-900)', fontFamily: "'Inter', sans-serif" }}>
      {/* Sticky Navigation */}
      <header className="nav-bar" style={{
        position: 'sticky',
        top: 0,
        backgroundColor: '#fffefb',
        borderBottom: '1px solid #f0eae1',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'space-between',
        padding: '1rem 2rem',
        zIndex: 100,
        boxShadow: '0 2px 8px rgba(32, 21, 21, 0.03)'
      }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
          <Bot size={24} color="#ff4f00" />
          <span style={{
            fontFamily: 'system-ui, sans-serif',
            fontSize: '1.25rem',
            fontWeight: 700,
            letterSpacing: '-0.5px',
            color: '#201515'
          }}>
            MedChat
          </span>
        </div>

        <nav style={{ display: 'flex', alignItems: 'center', gap: '2rem' }}>
          <a href="#features" className="nav-link" style={{ textDecoration: 'none', color: '#201515', fontSize: '0.9rem', fontWeight: 500 }}>Features</a>
          <a href="#how-it-works" className="nav-link" style={{ textDecoration: 'none', color: '#201515', fontSize: '0.9rem', fontWeight: 500 }}>How it Works</a>
          <a href="#security" className="nav-link" style={{ textDecoration: 'none', color: '#201515', fontSize: '0.9rem', fontWeight: 500 }}>Security</a>
        </nav>

        <div style={{ display: 'flex', alignItems: 'center', gap: '1rem' }}>
          <a href="http://localhost:3000" className="btn btn-ghost" style={{
            textDecoration: 'none',
            fontSize: '0.875rem',
            padding: '0.5rem 1rem',
            border: '1px solid #c5c0b1',
            borderRadius: '12px',
            color: '#201515',
            fontWeight: 600
          }}>
            Doctor Portal
          </a>
          <Link href="/chat" className="btn btn-primary" style={{
            textDecoration: 'none',
            backgroundColor: '#ff4f00',
            color: '#fffefb',
            padding: '0.5rem 1.25rem',
            borderRadius: '12px',
            fontWeight: 600,
            fontSize: '0.875rem',
            display: 'inline-flex',
            alignItems: 'center',
            gap: '0.4rem',
            boxShadow: '0 4px 12px rgba(255, 79, 0, 0.15)'
          }}>
            Consult AI <ArrowRight size={14} />
          </Link>
        </div>
      </header>

      {/* Hero Section */}
      <section className="hero-band" style={{
        padding: '6rem 2rem 5rem',
        maxWidth: '1200px',
        margin: '0 auto',
        textAlign: 'center'
      }}>
        <div style={{
          display: 'inline-flex',
          alignItems: 'center',
          gap: '0.5rem',
          backgroundColor: '#f8f4f0',
          padding: '0.4rem 1rem',
          borderRadius: '9999px',
          border: '1px solid #e8e2d8',
          fontSize: '0.8rem',
          fontWeight: 600,
          color: '#ff4f00',
          marginBottom: '2rem',
          textTransform: 'uppercase',
          letterSpacing: '1px'
        }}>
          <Activity size={12} /> Powered by Advanced Medical RAG
        </div>

        <h1 style={{
          fontFamily: 'system-ui, -apple-system, BlinkMacSystemFont, sans-serif',
          fontSize: '3.75rem',
          fontWeight: 800,
          lineHeight: '1.1',
          letterSpacing: '-1.5px',
          color: '#201515',
          maxWidth: '850px',
          margin: '0 auto 1.5rem',
          textAlign: 'center'
        }}>
          Your health questions,<br />answered with clinical precision.
        </h1>

        <p style={{
          fontSize: '1.25rem',
          lineHeight: '1.6',
          color: '#605d52',
          maxWidth: '650px',
          margin: '0 auto 2.5rem'
        }}>
          MedChat is a secure, HIPAA-compliant patient communication assistant. Ask questions and get answers instantly grounded in your doctor's verified knowledge bases.
        </p>

        <div style={{ display: 'flex', justifyContent: 'center', gap: '1rem' }}>
          <Link href="/chat" className="btn btn-primary" style={{
            textDecoration: 'none',
            backgroundColor: '#ff4f00',
            color: '#fffefb',
            padding: '1rem 2.25rem',
            borderRadius: '12px',
            fontSize: '1.1rem',
            fontWeight: 700,
            display: 'inline-flex',
            alignItems: 'center',
            gap: '0.5rem',
            boxShadow: '0 8px 24px rgba(255, 79, 0, 0.25)',
            transition: 'transform 0.2s ease'
          }}>
            Consult MedChat AI <ArrowRight size={18} />
          </Link>
        </div>

        {/* Visual Mockup Frame */}
        <div style={{
          marginTop: '4.5rem',
          backgroundColor: '#ffffff',
          borderRadius: '24px',
          padding: '1.25rem',
          border: '1px solid #e8e2d8',
          boxShadow: '0 20px 48px rgba(32, 21, 21, 0.08)',
          maxWidth: '900px',
          marginRight: 'auto',
          marginLeft: 'auto',
          overflow: 'hidden'
        }}>
          <div style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            borderBottom: '1px solid #f0eae1',
            paddingBottom: '0.75rem',
            marginBottom: '1rem'
          }}>
            <div style={{ display: 'flex', gap: '6px' }}>
              <span style={{ width: '10px', height: '10px', borderRadius: '50%', backgroundColor: '#ff5f56' }} />
              <span style={{ width: '10px', height: '10px', borderRadius: '50%', backgroundColor: '#ffbd2e' }} />
              <span style={{ width: '10px', height: '10px', borderRadius: '50%', backgroundColor: '#27c93f' }} />
            </div>
            <div style={{ fontSize: '0.8rem', color: '#939084', fontWeight: 500 }}>MedChat Clinical RAG Agent</div>
            <div style={{ width: '30px' }} />
          </div>

          <div style={{
            display: 'flex',
            flexDirection: 'column',
            gap: '1rem',
            textAlign: 'left',
            padding: '0.5rem'
          }}>
            <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
              <div style={{
                backgroundColor: '#ff4f00',
                color: '#ffffff',
                borderRadius: '16px 16px 4px 16px',
                padding: '0.75rem 1.25rem',
                maxWidth: '70%',
                fontSize: '0.9rem',
                fontWeight: 500
              }}>
                What is the typical dosage for lisinopril and what are key side effects?
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-start' }}>
              <div style={{
                backgroundColor: '#f8f4f0',
                color: '#201515',
                borderRadius: '16px 16px 16px 4px',
                padding: '1rem 1.25rem',
                maxWidth: '75%',
                fontSize: '0.9rem',
                border: '1px solid #f0eae1',
                lineHeight: '1.6'
              }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '0.4rem', color: '#ff4f00', fontSize: '0.75rem', fontWeight: 700, marginBottom: '0.5rem', textTransform: 'uppercase', letterSpacing: '0.5px' }}>
                  <Zap size={12} /> Grounded Response
                </div>
                The typical starting dose of lisinopril for hypertension is 10 mg once daily, adjusted based on response. Key side effects include a dry cough, hyperkalemia, and dizziness. Seek immediate medical attention if you experience severe swelling of the face, lips, or tongue.
                <div style={{ marginTop: '0.75rem', borderTop: '1px solid #e8e2d8', paddingTop: '0.5rem', display: 'flex', alignItems: 'center', justifyContent: 'space-between', fontSize: '0.75rem' }}>
                  <span style={{ color: '#15803d', fontWeight: 600 }}>● High confidence</span>
                  <span style={{ color: '#939084' }}>Sources: Lisinopril_Guidelines.pdf</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Feature Highlights Grid */}
      <section id="features" className="content-band-cream" style={{
        backgroundColor: '#f8f4f0',
        padding: '5rem 2rem',
        borderTop: '1px solid #f0eae1',
        borderBottom: '1px solid #f0eae1'
      }}>
        <div style={{ maxWidth: '1200px', margin: '0 auto' }}>
          <div style={{ textAlign: 'center', marginBottom: '4rem' }}>
            <span className="eyebrow-uppercase" style={{
              color: '#ff4f00',
              fontWeight: 600,
              fontSize: '0.85rem',
              letterSpacing: '1px',
              textTransform: 'uppercase',
              display: 'block',
              marginBottom: '0.75rem'
            }}>
              Grounded AI Engine
            </span>
            <h2 style={{
              fontSize: '2.5rem',
              fontWeight: 800,
              color: '#201515',
              letterSpacing: '-1px'
            }}>
              Engineered for patient trust and safety
            </h2>
          </div>

          <div style={{
            display: 'grid',
            gridTemplateColumns: 'repeat(auto-fit, minmax(280px, 1fr))',
            gap: '2rem'
          }}>
            {/* Card 1 */}
            <div className="card-content" style={{
              backgroundColor: '#fffefb',
              padding: '2rem',
              borderRadius: '12px',
              border: '1px solid #e8e2d8',
              boxShadow: '0 4px 12px rgba(32, 21, 21, 0.02)'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', width: '48px', height: '48px', borderRadius: '12px', backgroundColor: '#fff0e0', color: '#ff4f00', marginBottom: '1.25rem' }}>
                <Users size={24} />
              </div>
              <h3 style={{ fontSize: '1.25rem', fontWeight: 700, color: '#201515', marginBottom: '0.75rem' }}>Doctor-in-the-Loop</h3>
              <p style={{ color: '#605d52', fontSize: '0.95rem', lineHeight: '1.5' }}>
                If our RAG retriever scores below your doctor's configured confidence threshold, the query routes automatically to the clinical review queue for manual screening.
              </p>
            </div>

            {/* Card 2 */}
            <div className="card-content" style={{
              backgroundColor: '#fffefb',
              padding: '2rem',
              borderRadius: '12px',
              border: '1px solid #e8e2d8',
              boxShadow: '0 4px 12px rgba(32, 21, 21, 0.02)'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', width: '48px', height: '48px', borderRadius: '12px', backgroundColor: '#fff0e0', color: '#ff4f00', marginBottom: '1.25rem' }}>
                <Heart size={24} />
              </div>
              <h3 style={{ fontSize: '1.25rem', fontWeight: 700, color: '#201515', marginBottom: '0.75rem' }}>Safety-First Classifier</h3>
              <p style={{ color: '#605d52', fontSize: '0.95rem', lineHeight: '1.5' }}>
                Two-tier classifier runs regex matching and fast LLM evaluations to flag red flags (cardiac, stroke, overdose) instantly and direct patients to emergency services.
              </p>
            </div>

            {/* Card 3 */}
            <div className="card-content" style={{
              backgroundColor: '#fffefb',
              padding: '2rem',
              borderRadius: '12px',
              border: '1px solid #e8e2d8',
              boxShadow: '0 4px 12px rgba(32, 21, 21, 0.02)'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', width: '48px', height: '48px', borderRadius: '12px', backgroundColor: '#fff0e0', color: '#ff4f00', marginBottom: '1.25rem' }}>
                <Shield size={24} />
              </div>
              <h3 style={{ fontSize: '1.25rem', fontWeight: 700, color: '#201515', marginBottom: '0.75rem' }}>HIPAA Compliance</h3>
              <p style={{ color: '#605d52', fontSize: '0.95rem', lineHeight: '1.5' }}>
                End-to-end data privacy with strict multi-tenant database isolation, automated PII masking on query pipelines, and secure magic link authentication.
              </p>
            </div>

            {/* Card 4 (Dark Accent Card) */}
            <div className="card-feature-dark" style={{
              backgroundColor: '#201515',
              color: '#fffefb',
              padding: '2rem',
              borderRadius: '12px',
              boxShadow: '0 8px 24px rgba(32, 21, 21, 0.15)'
            }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'center', width: '48px', height: '48px', borderRadius: '12px', backgroundColor: 'rgba(255, 79, 0, 0.2)', color: '#ff4f00', marginBottom: '1.25rem' }}>
                <FileText size={24} />
              </div>
              <h3 style={{ fontSize: '1.25rem', fontWeight: 700, color: '#fffefb', marginBottom: '0.75rem' }}>Knowledge Base Integration</h3>
              <p style={{ color: '#c5c0b1', fontSize: '0.95rem', lineHeight: '1.5' }}>
                Hybrid full-text and semantic search combines with Reciprocal Rank Fusion (RRF) to retrieve the most relevant guidelines from your doctor's private reference books.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* How it Works / Workflow section */}
      <section id="how-it-works" style={{
        padding: '5rem 2rem',
        maxWidth: '1200px',
        margin: '0 auto'
      }}>
        <div style={{ textAlign: 'center', marginBottom: '4rem' }}>
          <span className="eyebrow-uppercase" style={{
            color: '#ff4f00',
            fontWeight: 600,
            fontSize: '0.85rem',
            letterSpacing: '1px',
            textTransform: 'uppercase',
            display: 'block',
            marginBottom: '0.75rem'
          }}>
            Automated Architecture
          </span>
          <h2 style={{
            fontSize: '2.5rem',
            fontWeight: 800,
            color: '#201515',
            letterSpacing: '-1px'
          }}>
            How MedChat RAG processes queries
          </h2>
        </div>

        <div style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(250px, 1fr))',
          gap: '2.5rem',
          position: 'relative'
        }}>
          {/* Step 1 */}
          <div style={{ position: 'relative' }}>
            <div style={{ fontSize: '3rem', fontWeight: 800, color: '#ff4f00', opacity: 0.15, lineHeight: 1, marginBottom: '0.5rem' }}>01</div>
            <h4 style={{ fontSize: '1.15rem', fontWeight: 700, color: '#201515', marginBottom: '0.5rem' }}>Safety Pre-Check</h4>
            <p style={{ color: '#605d52', fontSize: '0.9rem' }}>
              The emergency classifier checks for critical symptoms. If triggered, RAG bypasses and returns a red-flag warning instantly.
            </p>
          </div>

          {/* Step 2 */}
          <div style={{ position: 'relative' }}>
            <div style={{ fontSize: '3rem', fontWeight: 800, color: '#ff4f00', opacity: 0.15, lineHeight: 1, marginBottom: '0.5rem' }}>02</div>
            <h4 style={{ fontSize: '1.15rem', fontWeight: 700, color: '#201515', marginBottom: '0.5rem' }}>Hybrid Retrieval</h4>
            <p style={{ color: '#605d52', fontSize: '0.9rem' }}>
              Queries are mapped via dense embedding vectors and Postgres FTS indexes. RRF ranks the best matching textbook passages.
            </p>
          </div>

          {/* Step 3 */}
          <div style={{ position: 'relative' }}>
            <div style={{ fontSize: '3rem', fontWeight: 800, color: '#ff4f00', opacity: 0.15, lineHeight: 1, marginBottom: '0.5rem' }}>03</div>
            <h4 style={{ fontSize: '1.15rem', fontWeight: 700, color: '#201515', marginBottom: '0.5rem' }}>PII Anonymization</h4>
            <p style={{ color: '#605d52', fontSize: '0.9rem' }}>
              The query's personal identifiers are masked before reaching public LLMs, and retrieved knowledge is fused into context safely.
            </p>
          </div>

          {/* Step 4 */}
          <div style={{ position: 'relative' }}>
            <div style={{ fontSize: '3rem', fontWeight: 800, color: '#ff4f00', opacity: 0.15, lineHeight: 1, marginBottom: '0.5rem' }}>04</div>
            <h4 style={{ fontSize: '1.15rem', fontWeight: 700, color: '#201515', marginBottom: '0.5rem' }}>Verification & Grade</h4>
            <p style={{ color: '#605d52', fontSize: '0.9rem' }}>
              The Output Validator calculates a confidence score. If it fails validation, the answer is flagged for Doctor review.
            </p>
          </div>
        </div>
      </section>

      {/* Security Band */}
      <section id="security" style={{
        backgroundColor: '#201515',
        color: '#fffefb',
        padding: '5rem 2rem',
        textAlign: 'center'
      }}>
        <div style={{ maxWidth: '800px', margin: '0 auto' }}>
          <div style={{ display: 'inline-flex', alignItems: 'center', justifyContent: 'center', width: '56px', height: '56px', borderRadius: '50%', backgroundColor: 'rgba(255, 79, 0, 0.15)', color: '#ff4f00', marginBottom: '1.5rem' }}>
            <Lock size={28} />
          </div>
          <h2 style={{ fontSize: '2.5rem', fontWeight: 800, color: '#fffefb', marginBottom: '1.25rem', letterSpacing: '-1px' }}>
            HIPAA Compliant & Fully Isolated
          </h2>
          <p style={{ color: '#c5c0b1', fontSize: '1.1rem', lineHeight: '1.6', marginBottom: '2.5rem' }}>
            Each doctor has a private environment with database-level isolation (RLS). Patient data is guarded by magic links and session token signing. Your health information never trains generic models.
          </p>
          <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'center', gap: '2rem' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <span style={{ color: '#ff4f00', fontWeight: 700 }}>✓</span> Row-Level Security
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <span style={{ color: '#ff4f00', fontWeight: 700 }}>✓</span> AES-256 Encryption
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem' }}>
              <span style={{ color: '#ff4f00', fontWeight: 700 }}>✓</span> Session Key Signing
            </div>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="footer" style={{
        backgroundColor: '#130b0b',
        color: '#939084',
        padding: '4rem 2rem',
        borderTop: '1px solid #201515'
      }}>
        <div style={{ maxWidth: '1200px', margin: '0 auto', display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', gap: '2rem' }}>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '0.5rem', color: '#fffefb', marginBottom: '1rem' }}>
              <Bot size={20} color="#ff4f00" />
              <span style={{ fontWeight: 700 }}>MedChat AI</span>
            </div>
            <p style={{ color: '#939084', maxWidth: '300px', fontSize: '0.85rem' }}>
              Empowering clinic staff and patients with grounded, clinical-grade medical AI systems.
            </p>
          </div>

          <div style={{ display: 'flex', gap: '4rem' }}>
            <div>
              <h5 style={{ color: '#fffefb', marginBottom: '1rem', fontSize: '0.9rem', fontWeight: 600 }}>Portals</h5>
              <ul style={{ listStyle: 'none', padding: 0, margin: 0, display: 'flex', flexDirection: 'column', gap: '0.5rem', fontSize: '0.85rem' }}>
                <li><Link href="/chat" style={{ color: '#939084', textDecoration: 'none' }}>Patient Assistant</Link></li>
                <li><a href="http://localhost:3000" style={{ color: '#939084', textDecoration: 'none' }}>Doctor Panel</a></li>
                <li><a href="http://localhost:3000/review-queue" style={{ color: '#939084', textDecoration: 'none' }}>Review Queue</a></li>
              </ul>
            </div>

            <div>
              <h5 style={{ color: '#fffefb', marginBottom: '1rem', fontSize: '0.9rem', fontWeight: 600 }}>Security</h5>
              <ul style={{ listStyle: 'none', padding: 0, margin: 0, display: 'flex', flexDirection: 'column', gap: '0.5rem', fontSize: '0.85rem' }}>
                <li><a href="#security" style={{ color: '#939084', textDecoration: 'none' }}>HIPAA Statement</a></li>
                <li><a href="#security" style={{ color: '#939084', textDecoration: 'none' }}>Data Isolation</a></li>
                <li><a href="#security" style={{ color: '#939084', textDecoration: 'none' }}>Privacy Policy</a></li>
              </ul>
            </div>
          </div>
        </div>

        <div style={{ maxWidth: '1200px', margin: '2rem auto 0', paddingTop: '2rem', borderTop: '1px solid #201515', fontSize: '0.8rem', display: 'flex', justifyContent: 'space-between', flexWrap: 'wrap', gap: '1rem' }}>
          <span>© {new Date().getFullYear()} MedChat Inc. All rights reserved.</span>
          <span>Designed under clinical guidelines and safety standards.</span>
        </div>
      </footer>
    </div>
  );
}
